package com.efemoto.motodiagpro

import java.util.Locale
import kotlin.math.abs

/**
 * Android cihaz içi çoklu sensör füzyonu ve kök neden korelasyon motoru.
 * Motor ECU + ABS ECU kodlarını ve canlı 17 sensörü çapraz değerlendirir.
 */
object DiagnosticIntelligence {

    private val shared5VCodes = setOf("P0107", "P0108", "P0112", "P0113", "P0122", "P0123", "P2135")
    private val absWheelCodes = setOf("C0031", "C0032", "C0034", "C0035", "C0037", "C0040", "C0045", "11", "12", "42")
    private val absHydraulicCodes = setOf("C0010", "C0011", "C0014", "C0015", "C0020", "C1100")

    data class CorrelationReport(
        val riskScore: Int,
        val insights: List<String>
    )

    fun analyze(
        engineCodes: List<String>,
        absCodes: List<String>,
        live: Map<String, Double>
    ): CorrelationReport {
        val plain = (engineCodes + absCodes)
            .map { it.substringBefore(" •").substringBefore("-").trim().uppercase(Locale.US) }
            .filter { it.isNotBlank() }
            .toSet()

        val insights = mutableListOf<String>()
        var score = 0

        // 1) Ortak 5V sensör referans / şase korelasyonu
        val fiveV = plain.intersect(shared5VCodes).sorted()
        if (fiveV.size >= 2) {
            score += 30
            insights.add(
                "KRİTİK KÖK NEDEN [Ortak 5V Hattı]: ${fiveV.joinToString(", ")} birlikte oluşmuş. " +
                    "Tek tek sensör değiştirmeyin; ortak 5V referans ve sensör şase hattını ölçün."
            )
        }

        // 2) ABS besleme / voltaj / CAN korelasyonu
        val hasAbsPower = "U0121" in plain || "C1200" in plain ||
            (plain.any { it in absHydraulicCodes } && plain.any { it in setOf("P0560", "P0562", "P0563", "46") })
        if (hasAbsPower) {
            score += 35
            insights.add(
                "KRİTİK KÖK NEDEN [ABS Güç/CAN]: ABS modülü besleme/şarj veya CAN hattı kaynaklı devre dışı kalıyor olabilir. " +
                    "ABS sigortalarını, şasesini, konjektör voltajını ve CAN-H/L direncini (~60 Ohm) doğrulayın."
            )
        }

        // 3) ABS tekerlek hız sensörü korelasyonu
        val wheelHits = plain.intersect(absWheelCodes).sorted()
        if (wheelHits.isNotEmpty()) {
            score += 25
            insights.add(
                "ABS TEKERLEK SENSÖRÜ (${wheelHits.joinToString(", ")}): Sensör-halka hava aralığını (0.5-1.5 mm), " +
                    "okuyucu halka eğriliğini ve kablo ezilmesini kontrol edin."
            )
        }

        // 4) Yakıt / Hava karışım üçgeni (STFT + LTFT + MAP + P0171/P0172)
        val stft = live["stft"]
        val ltft = live["ltft"]
        val mapVal = live["map"]
        val rpm = live["rpm"]
        val totalTrim = if (stft != null || ltft != null) (stft ?: 0.0) + (ltft ?: 0.0) else null

        if ("P0171" in plain || (totalTrim != null && totalTrim > 18.0)) {
            score += 20
            val detail = if (rpm != null && rpm < 2200 && mapVal != null && mapVal > 52.0) {
                "Rölantide yüksek MAP (${mapVal.toInt()} kPa) + pozitif trim → EMME/VAKUM KAÇAĞI ihtimali çok yüksek."
            } else {
                "Fakir karışım: rölanti ve 3500 RPM'de STFT'yi karşılaştırarak vakum kaçağı ile yakıt basıncını ayırın."
            }
            insights.add("KARIŞIM ANALİZİ: $detail")
        } else if ("P0172" in plain || (totalTrim != null && totalTrim < -18.0)) {
            score += 20
            insights.add("KARIŞIM ANALİZİ: Zengin karışım (toplam trim ${"%.1f".format(Locale.US, totalTrim ?: 0.0)}%). Hava filtresi, ECT ve enjektör sızdırmazlığı kontrol edilmeli.")
        }

        // 5) KOEO MAP barometrik tutarlılık
        if (rpm != null && rpm == 0.0 && mapVal != null && (mapVal < 82.0 || mapVal > 107.0)) {
            score += 15
            insights.add("SENSÖR FÜZYONU: Motor stopta (0 RPM) MAP ${mapVal.toInt()} kPa okunuyor (normal ~90-102 kPa). MAP sensörü veya 5V/şase sapmış olabilir.")
        }

        // 6) Şarj eğrisi & Hararet koruması
        val coolant = live["coolant"]
        if (coolant != null && coolant >= 110.0) {
            score += 40
            insights.add("KRİTİK HARARET: ${coolant.toInt()} °C! Motoru zorlamayın; fan, termostat ve soğutma sıvısını kontrol edin.")
        } else if (coolant != null && coolant > 103.0) {
            score += 20
            insights.add("HARARET UYARISI: ${coolant.toInt()} °C.")
        }

        val volt = live["voltage"]
        if (volt != null) {
            when {
                volt > 15.0 -> {
                    score += 35
                    insights.add("AŞIRI ŞARJ (${"%.2f".format(Locale.US, volt)} V): Konjektör riski! Yüksek voltaj ECU ve ABS beynine zarar verebilir.")
                }
                rpm != null && rpm >= 2000.0 && volt < 13.1 -> {
                    score += 25
                    insights.add("YETERSİZ ŞARJ (${"%.2f".format(Locale.US, volt)} V @ ${rpm.toInt()} RPM): Stator ve konjektör test edilmeli.")
                }
                volt in 0.1..11.79 -> {
                    score += 20
                    insights.add("DÜŞÜK VOLTAJ (${"%.2f".format(Locale.US, volt)} V): Akü ve şase kontrol edilmeli; düşük voltaj ABS'yi devre dışı bırakabilir.")
                }
            }
        }

        return CorrelationReport(score.coerceIn(0, 100), insights)
    }
}
