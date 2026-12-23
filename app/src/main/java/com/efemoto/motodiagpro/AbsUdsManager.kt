package com.efemoto.motodiagpro

import java.util.Locale

/**
 * Viecar Wi-Fi (ELM327 TCP) üzerinden gerçek ISO 15765-4 CAN / ISO-TP UDS (ISO 14229)
 * ABS ECU Tarama, Arıza Okuma/Silme ve 0x27 SecurityAccess (Seed-Key) yöneticisi.
 */
class AbsUdsManager(
    private val sendElm: (String, Int) -> String,
    private val onReconnect: (() -> Unit)? = null
) {
    data class AbsAddress(
        val name: String,
        val txHex: String,
        val rxHex: String,
        val extended: Boolean = false
    )

    data class UdsResult(
        val ok: Boolean,
        val rawHex: String,
        val data: ByteArray = ByteArray(0),
        val nrc: Int? = null,
        val message: String
    )

    data class AbsDtc(
        val code: String,
        val ftb: String,
        val statusByte: Int,
        val statusLabel: String
    )

    data class SeedResponse(
        val ok: Boolean,
        val level: Int,
        val seedHex: String = "",
        val alreadyUnlocked: Boolean = false,
        val nrc: Int? = null,
        val message: String
    )

    data class DiscoveredAbs(
        val address: AbsAddress,
        val vendor: String,
        val identification: Map<String, String>
    )

    private var failedKeyAttempts = 0
    private var hardLocked = false
    @Volatile private var activeAddress: AbsAddress? = null
    var lastSeedHex: String = ""
        private set
    var lastSeedLevel: Int = 0x01
        private set
    var lastAbsProfileSummary: String = "Henüz ABS modülüne bağlanılmadı."
        private set

    fun isAbsModeActive(): Boolean = activeAddress != null

    companion object {
        val CANDIDATES = listOf(
            AbsAddress("Bosch / Standart ABS", "760", "768"),
            AbsAddress("Yamaha / ADVICS ABS", "7B0", "7B8"),
            AbsAddress("Honda / Nissin ABS", "720", "728"),
            AbsAddress("Bosch Gen9 ABS/ESP", "713", "71B"),
            AbsAddress("Continental MK60/100", "7A0", "7A8"),
            AbsAddress("ABS / IMU Modülü", "740", "748"),
            AbsAddress("Şasi / ABS Modülü", "7D0", "7D8"),
            AbsAddress("İkincil ECU / ABS-TCU", "7E2", "7EA")
        )

        val SAFE_SEED_LEVELS = listOf(0x01, 0x03, 0x05, 0x11, 0x13, 0x21)

        fun nrcMessage(nrc: Int): String = when (nrc) {
            0x11 -> "0x11 serviceNotSupported: Servis bu ABS ECU tarafından desteklenmiyor."
            0x12 -> "0x12 subFunctionNotSupported: Alt fonksiyon / güvenlik seviyesi desteklenmiyor."
            0x13 -> "0x13 incorrectMessageLength: Mesaj uzunluğu uyumsuz."
            0x22 -> "0x22 conditionsNotCorrect: Ön koşullar sağlanmadı (motor kapalı, hız 0 olmalı)."
            0x24 -> "0x24 requestSequenceError: Önce RequestSeed alınmalı veya Extended Session açılmalı."
            0x31 -> "0x31 requestOutOfRange: DID / parametre aralık dışı."
            0x33 -> "0x33 securityAccessDenied: Önce 0x27 SecurityAccess kilidi açılmalı."
            0x35 -> "0x35 invalidKey: Gönderilen KEY geçersiz! Kilitlenmemek için algoritmayı doğrulayın."
            0x36 -> "0x36 exceededNumberOfAttempts: Maksimum hata aşıldı — ECU güvenlik kilidine geçti!"
            0x37 -> "0x37 requiredTimeDelayNotExpired: ECU bekleme süresi dolmadı; kontak açık bekleyin."
            0x7E -> "0x7E subFunctionNotSupportedInActiveSession: Önce 0x10 03 Extended Session açın."
            0x7F -> "0x7F serviceNotSupportedInActiveSession: Önce 0x10 03 Extended Session açın."
            else -> "NRC 0x%02X".format(Locale.US, nrc)
        }
    }

    fun resetLockoutGuard() {
        failedKeyAttempts = 0
        hardLocked = false
    }

    fun lockoutStatusText(): String = when {
        hardLocked -> "KİLİTLİ (NRC 0x36 — kontak kapatıp bekleyin)"
        failedKeyAttempts >= 2 -> "DURDURULDU ($failedKeyAttempts/2 geçersiz key — sıfırlamadan göndermeyin)"
        else -> "GÜVENLİ ($failedKeyAttempts/2 hata)"
    }

    fun configureAddress(addr: AbsAddress) {
        val proto = if (addr.extended) "ATSP7" else "ATSP6"
        listOf(
            proto,
            "ATH0",
            "ATS1",
            "ATCAF1",
            "ATAL",
            "ATST96",
            "ATSH${addr.txHex.uppercase(Locale.US)}",
            "ATCRA${addr.rxHex.uppercase(Locale.US)}",
            "ATFCSH${addr.txHex.uppercase(Locale.US)}",
            "ATFCSD300000",
            "ATFCSM1"
        ).forEach { cmd -> sendElm(cmd, 2500) }
        activeAddress = addr
    }

    fun restoreStandardObd() {
        listOf("ATSP0", "ATSH7DF", "ATCRA", "ATFCSM0", "ATCAF1", "ATH0", "ATS0").forEach { cmd ->
            try { sendElm(cmd, 2000) } catch (_: Exception) {}
        }
        activeAddress = null
    }

    fun reassembleIsoTp(raw: String): ByteArray? {
        val upper = raw.uppercase(Locale.US)
        if (upper.isBlank() ||
            listOf("NO DATA", "UNABLE TO CONNECT", "CAN ERROR", "STOPPED", "ERROR", "?").any { upper.contains(it) }
        ) return null

        val lines = upper.replace("\r", "\n").lines().map { it.trim() }.filter { it.isNotEmpty() }
        val indexed = sortedMapOf<Int, ByteArray>()
        var declaredLen: Int? = null
        for (ln in lines) {
            if (Regex("^[0-9A-F]{3}$").matches(ln)) {
                declaredLen = ln.toInt(16)
                continue
            }
            val m = Regex("^([0-9A-F])\\s*:\\s*([0-9A-F\\s]+)$").find(ln)
            if (m != null) {
                val seq = m.groupValues[1].toInt(16)
                val hex = m.groupValues[2].replace(Regex("[^0-9A-F]"), "")
                if (hex.length >= 2 && hex.length % 2 == 0) {
                    indexed[seq] = hexToBytes(hex)
                }
            }
        }
        if (indexed.isNotEmpty()) {
            val out = mutableListOf<Byte>()
            indexed.values.forEach { arr -> arr.forEach { out.add(it) } }
            val bytes = out.toByteArray()
            return if (declaredLen != null && declaredLen > 0 && declaredLen < bytes.size) {
                bytes.copyOf(declaredLen)
            } else bytes
        }

        val frames = lines.mapNotNull { ln ->
            val hex = ln.replace(Regex("[^0-9A-F]"), "")
            if (hex.length >= 2 && hex.length % 2 == 0) hexToBytes(hex) else null
        }
        if (frames.isEmpty()) return null
        // 7F xx 78 ResponsePending satırını atla
        return frames.firstOrNull { !(it.size >= 3 && (it[0].toInt() and 0xFF) == 0x7F && (it[2].toInt() and 0xFF) == 0x78) }
            ?: frames.last()
    }

    fun udsExchange(payload: ByteArray, timeoutMs: Int = 3500): UdsResult {
        val sid = payload.firstOrNull()?.toInt()?.and(0xFF) ?: 0
        val reqHex = payload.joinToString("") { "%02X".format(Locale.US, it) }
        val raw = sendElm(reqHex, timeoutMs)
        val parsed = reassembleIsoTp(raw)
            ?: return UdsResult(false, raw, message = "ABS ECU 0x%02X isteğine yanıt vermedi.".format(Locale.US, sid))

        val first = parsed[0].toInt() and 0xFF
        if (first == 0x7F && parsed.size >= 3) {
            val nrc = parsed[2].toInt() and 0xFF
            return UdsResult(false, bytesToHex(parsed), nrc = nrc, message = nrcMessage(nrc))
        }
        val expectedPos = (sid + 0x40) and 0xFF
        if (first != expectedPos) {
            return UdsResult(false, bytesToHex(parsed), message = "Beklenmeyen UDS yanıtı: ${bytesToHex(parsed)}")
        }
        return UdsResult(
            ok = true,
            rawHex = bytesToHex(parsed),
            data = if (parsed.size > 1) parsed.copyOfRange(1, parsed.size) else ByteArray(0),
            message = "Olumlu UDS yanıtı alındı."
        )
    }

    fun discoverModules(): List<DiscoveredAbs> {
        val found = mutableListOf<DiscoveredAbs>()
        for (cand in CANDIDATES) {
            try {
                onReconnect?.invoke()
                configureAddress(cand)
                val probe = udsExchange(byteArrayOf(0x3E, 0x00), 2500)
                val alive = probe.ok || probe.nrc != null
                if (!alive) {
                    val sProbe = udsExchange(byteArrayOf(0x10, 0x01), 2500)
                    if (!sProbe.ok && sProbe.nrc == null) continue
                }
                val ident = readIdentification()
                val vendor = detectVendor(ident)
                found.add(DiscoveredAbs(cand, vendor, ident))
            } catch (_: Exception) {
                continue
            }
        }
        if (found.isNotEmpty()) {
            val top = found.first()
            lastAbsProfileSummary = "${top.address.name} (0x${top.address.txHex}/0x${top.address.rxHex}, Tedarikçi: ${top.vendor})"
        }
        return found
    }

    fun readIdentification(): Map<String, String> {
        val dids = listOf(
            0xF187 to "Parça No",
            0xF189 to "Yazılım Sürümü",
            0xF190 to "VIN",
            0xF191 to "Donanım No",
            0xF197 to "Sistem Adı"
        )
        val out = linkedMapOf<String, String>()
        for ((did, label) in dids) {
            val res = udsExchange(byteArrayOf(0x22, ((did shr 8) and 0xFF).toByte(), (did and 0xFF).toByte()), 2000)
            if (res.ok && res.data.size > 2) {
                val payload = res.data.copyOfRange(2, res.data.size)
                val ascii = payload.map { it.toInt() and 0xFF }.filter { it in 32..126 }.map { it.toChar() }.joinToString("").trim()
                out[label] = ascii.ifBlank { bytesToHex(payload) }
            }
        }
        return out
    }

    fun readAbsDtcs(): Pair<Boolean, List<AbsDtc>> {
        val res = udsExchange(byteArrayOf(0x19, 0x02, 0xFF.toByte()), 4500)
        if (!res.ok) return false to emptyList()
        if (res.data.size < 2) return true to emptyList()
        val list = mutableListOf<AbsDtc>()
        var i = 2
        while (i + 3 < res.data.size) {
            val b0 = res.data[i].toInt() and 0xFF
            val b1 = res.data[i + 1].toInt() and 0xFF
            val ftb = res.data[i + 2].toInt() and 0xFF
            val st = res.data[i + 3].toInt() and 0xFF
            val family = when ((b0 shr 6) and 0x03) { 0 -> 'P'; 1 -> 'C'; 2 -> 'B'; else -> 'U' }
            val code = "$family${(b0 shr 4) and 0x03}%X%X%X".format(Locale.US, b0 and 0x0F, (b1 shr 4) and 0x0F, b1 and 0x0F)
            val labels = mutableListOf<String>()
            if ((st and 0x01) != 0) labels.add("AKTİF")
            if ((st and 0x08) != 0) labels.add("ONAYLI")
            if ((st and 0x04) != 0) labels.add("BEKLEYEN")
            if ((st and 0x80) != 0) labels.add("LAMBA")
            list.add(AbsDtc(code, "%02X".format(Locale.US, ftb), st, labels.joinToString(" · ").ifBlank { "KAYITLI" }))
            i += 4
        }
        return true to list
    }

    fun clearAbsDtcs(): Pair<Boolean, String> {
        val res = udsExchange(byteArrayOf(0x14, 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte()), 5000)
        if (!res.ok) return false to res.message
        Thread.sleep(500)
        val (okRead, remaining) = readAbsDtcs()
        return when {
            !okRead -> false to "0x14 onaylandı ama doğrulama okuması yapılamadı."
            remaining.isEmpty() -> true to "ABS arıza kodları silindi ve yeniden okunarak sıfırlandığı doğrulandı."
            else -> false to "Silme sonrası aktif ABS kodları kaldı: ${remaining.joinToString { it.code }}"
        }
    }

    fun requestSeed(level: Int = 0x01, openExtended: Boolean = true): SeedResponse {
        if (level % 2 == 0) {
            return SeedResponse(false, level, message = "Seed seviyesi tek sayı olmalıdır (0x01, 0x03, 0x05, 0x11).")
        }
        if (openExtended) {
            udsExchange(byteArrayOf(0x10, 0x03), 2500)
        }
        val res = udsExchange(byteArrayOf(0x27, (level and 0xFF).toByte()), 3500)
        if (!res.ok) {
            if (res.nrc == 0x36) hardLocked = true
            return SeedResponse(false, level, nrc = res.nrc, message = res.message)
        }
        val seedBytes = if (res.data.size > 1) res.data.copyOfRange(1, res.data.size) else ByteArray(0)
        val hex = bytesToHex(seedBytes)
        val allZero = seedBytes.isNotEmpty() && seedBytes.all { it.toInt() == 0 }
        lastSeedHex = hex
        lastSeedLevel = level
        return SeedResponse(
            ok = true,
            level = level,
            seedHex = hex,
            alreadyUnlocked = allZero,
            message = if (allZero) "Seviye 0x%02X zaten açık (sıfır seed).".format(Locale.US, level)
            else "Seviye 0x%02X gerçek ABS Seed alındı: $hex".format(Locale.US, level)
        )
    }

    fun sendKey(level: Int, keyHex: String): UdsResult {
        if (hardLocked) {
            return UdsResult(false, "", message = "GÜVENLİK KİLİDİ: NRC 0x36 sonrası yeni anahtar gönderimi engellendi.")
        }
        if (failedKeyAttempts >= 2) {
            return UdsResult(false, "", message = "DENEME KORUMASI: Ardışık 2 geçersiz key sonrası kilit koruması devreye girdi.")
        }
        val cleaned = keyHex.uppercase(Locale.US).replace(Regex("[^0-9A-F]"), "")
        if (cleaned.isEmpty() || cleaned.length % 2 != 0) {
            return UdsResult(false, "", message = "Geçerli çift haneli HEX key girin (ör. A1 B2 C3 D4).")
        }
        val keyBytes = hexToBytes(cleaned)
        val sub = if (level % 2 == 1) (level + 1) else level
        val payload = byteArrayOf(0x27, (sub and 0xFF).toByte()) + keyBytes
        val res = udsExchange(payload, 3500)
        if (res.ok) {
            failedKeyAttempts = 0
            hardLocked = false
            return res.copy(message = "BAŞARILI! ABS Seviye 0x%02X kilidi açıldı (67 %02X).".format(Locale.US, level, sub))
        } else {
            failedKeyAttempts++
            if (res.nrc == 0x36) hardLocked = true
            return res
        }
    }

    private fun detectVendor(ident: Map<String, String>): String {
        val joined = ident.values.joinToString(" ").uppercase(Locale.US)
        return listOf("BOSCH", "NISSIN", "ADVICS", "CONTINENTAL", "ATE", "BREMBO", "DENSO", "KEIHIN")
            .firstOrNull { joined.contains(it) } ?: "Doğrulanmadı"
    }

    private fun hexToBytes(hex: String): ByteArray =
        ByteArray(hex.length / 2) { i -> hex.substring(i * 2, i * 2 + 2).toInt(16).toByte() }

    private fun bytesToHex(bytes: ByteArray): String =
        bytes.joinToString(" ") { "%02X".format(Locale.US, it.toInt() and 0xFF) }
}
