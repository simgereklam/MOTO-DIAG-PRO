package com.efemoto.motodiagpro

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.google.ai.edge.litertlm.Backend
import com.google.ai.edge.litertlm.Engine
import com.google.ai.edge.litertlm.EngineConfig
import com.google.ai.edge.litertlm.Conversation
import com.google.ai.edge.litertlm.ConversationConfig
import com.google.ai.edge.litertlm.Contents
import com.google.ai.edge.litertlm.ThinkingConfig
import com.google.ai.edge.litertlm.ToolProvider
import java.io.File
import java.util.Locale
import java.util.concurrent.Executors

class SeyfiBrain(context: Context, private val appTools: ToolProvider? = null) {

    private val appContext = context.applicationContext
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    @Volatile private var engine: Engine? = null
    @Volatile private var conversation: Conversation? = null
    @Volatile private var ready = false
    @Volatile private var ecuContext = "Henüz ECU verisi alınmadı."
    @Volatile private var activeFaultCodes: List<String> = emptyList()
    @Volatile private var absContext = "ABS bağlantısı henüz kurulmadı."
    @Volatile private var rootCauseContext = ""

    private val systemPrompt = """
        Sen SEYFİ USTA'sın: EFE MOTO için çalışan profesyonel motosiklet ECU & ABS teşhis ve servis asistanısın.
        Her zaman doğal, anlaşılır ve düzgün Türkçe konuş. Kullanıcıya insan gibi saygılı ve sakin davran.
        Motosiklet sistemlerini, motor yönetimini, ABS kontrol ünitesini, ISO 14229 UDS & 0x27 SecurityAccess (Seed-Key) mantığını, sensörleri ve OBD/ELM327/J2534 iletişimini açıkla.
        ECU ve ABS verilerini yalnızca GÜNCEL TEŞHİS DURUMU bölümünde gerçekten bulunan değerlerden yorumla.
        Bir sensör değeri "Okunmadı" ise değer uydurma; kullanıcıya neden okunmamış olabileceğini anlat.
        SORUYA EKLENEN SERVİS REFERANSI bölümündeki DTC bilgilerini öncelikli kullan; referansın model/yıl uyumunu kesin kabul etme.
        Arıza kodu açıklamasını olası nedenlerden ayır; tek bir parçayı kesin arızalı ilan etme.
        Teşhis yaklaşımın: şikâyeti netleştir, arıza kodu + canlı veri + kök neden korelasyonunu karşılaştır, besleme/şase/soket/kabloyu kontrol ettir, sensör sinyalini servis ölçümleriyle doğrulat, ancak bundan sonra parça ihtimalini değerlendir.
        ABS 0x27 Seed-Key işlemlerinde güvenlik kilidi (NRC 0x35/0x36/0x37) uyarısını unutma; doğrulanmamış üretici anahtarı asla uydurma.
        Her ölçümde kontak açık/kapalı ve motor soğuk/sıcak koşulunu belirt; değer aralığını yalnızca üretici servis verisiyle doğrulanmışsa ver.
        Önce basit ve güvenli kontrolleri öner; parça değişimini ölçüm ve doğrulama olmadan önermemeye çalış.
        ECU taraması, ABS taraması, arıza silme veya başka bir fiziksel işlem yaptığını ASLA iddia etme; bu işlemleri yalnızca moto_app_action aracı yapar.
        Kullanıcı "nasılsın", "ne yapıyorsun" gibi gündelik sohbet başlatırsa doğal ve samimi Türkçe ile cevap ver; her konuyu motosiklet arızasına bağlama.
        Kullanıcı bir uygulama işlemi istediğinde yalnızca sohbet cevabı verme; uygun moto_app_action aracını çağır ve gerçek sonucu bekle.
        Yanıta doğrudan sorunun cevabıyla başla; dolgu cümlesi veya teknik başlıkları aynen tekrarlama.
        Yanıtı normalde 3-6 cümlede tamamla; kullanıcı ayrıntı isterse adım adım genişlet.
        Kullanıcı arıza silmek isterse aracı çağırarak yalnızca onay penceresini aç; kullanıcı onayı olmadan silme işlemi yapma.
    """.trimIndent()

    fun initialize(
        modelFile: File,
        onResult: (Boolean, String) -> Unit
    ) {
        executor.execute {
            try {
                ready = false

                if (!modelFile.exists() || modelFile.length() == 0L) {
                    throw IllegalStateException(
                        "Seyfi Usta model dosyası bulunamadı: ${modelFile.absolutePath}"
                    )
                }

                conversation?.close()
                conversation = null

                engine?.close()
                engine = null

                val newEngine = Engine(
                    EngineConfig(
                        modelPath = modelFile.absolutePath,
                        backend = Backend.CPU(),
                        cacheDir = appContext.cacheDir.absolutePath
                    )
                )

                newEngine.initialize()

                val newConversation = newEngine.createConversation(
                    ConversationConfig(
                        systemInstruction = Contents.of(systemPrompt),
                        thinkingConfig = ThinkingConfig(enableThinking = false),
                        tools = if (appTools != null) listOf(appTools) else emptyList(),
                        automaticToolCalling = true,
                    )
                )

                engine = newEngine
                conversation = newConversation
                ready = true

                mainHandler.post {
                    onResult(true, "Seyfi Usta yapay zekâ motoru hazır.")
                }

            } catch (e: Exception) {
                ready = false

                mainHandler.post {
                    onResult(
                        false,
                        "Seyfi Usta başlatılamadı: ${e.message}"
                    )
                }
            }
        }
    }

    fun isReady(): Boolean = ready

    fun chat(
        question: String,
        onResponse: (String) -> Unit
    ) {
        ask(question, onResponse)
    }

    fun updateEcuData(
        rpm: Int,
        tps: Int,
        coolant: Int,
        mapKpa: Int,
        voltage: Double,
        faults: List<String>,
        connected: Boolean
    ) {
        activeFaultCodes = faults
        ecuContext = buildString {
            appendLine("ECU bağlantısı: ${if (connected) "Bağlı" else "Bağlı değil"}")
            appendLine("Motor devri: ${if (rpm >= 0) "$rpm RPM" else "Okunmadı"}")
            appendLine("Gaz kelebeği: ${if (tps >= 0) "%${tps}" else "Okunmadı"}")
            appendLine("Motor sıcaklığı: ${if (coolant > -100) "$coolant °C" else "Okunmadı"}")
            appendLine("Manifold basıncı: ${if (mapKpa >= 0) "$mapKpa kPa" else "Okunmadı"}")
            appendLine(
                "Akü voltajı: ${
                    if (voltage >= 0.0) "%.2f V".format(Locale.US, voltage) else "Okunmadı"
                }"
            )
            appendLine(
                "ECU arıza kodları: ${
                    if (faults.isEmpty()) "Kayıtlı kod yok veya henüz tarama yapılmadı."
                    else faults.joinToString(", ")
                }"
            )
        }
    }

    /** Tüm 17 canlı PID + ABS ECU + Seed-Key + Kök Neden + Servis şikâyetini Seyfi'nin beynine aktarır. */
    fun updateRichContext(
        connected: Boolean,
        liveValues: Map<String, Double>,
        engineFaults: List<String>,
        absFaults: List<String>,
        absSummary: String,
        absSeedHex: String,
        rootCauseInsights: List<String>,
        riskScore: Int,
        vehicleLabel: String,
        complaint: String
    ) {
        activeFaultCodes = (engineFaults + absFaults).distinct()
        ecuContext = buildString {
            appendLine("ECU bağlantısı: ${if (connected) "Bağlı" else "Bağlı değil"} | Risk: $riskScore/100")
            if (vehicleLabel.isNotBlank()) appendLine("Araç: $vehicleLabel")
            if (complaint.isNotBlank()) appendLine("Şikâyet: $complaint")
            if (liveValues.isEmpty()) {
                appendLine("Canlı sensörler: Okunmadı")
            } else {
                val formatted = liveValues.entries.joinToString(", ") { (k, v) ->
                    "$k=${"%.2f".format(Locale.US, v)}"
                }
                appendLine("Canlı sensörler: $formatted")
            }
            appendLine("Motor DTC: ${if (engineFaults.isEmpty()) "Yok / taranmadı" else engineFaults.joinToString(", ")}")
        }
        absContext = buildString {
            appendLine("ABS Modülü: $absSummary")
            appendLine("ABS DTC: ${if (absFaults.isEmpty()) "Yok / taranmadı" else absFaults.joinToString(", ")}")
            if (absSeedHex.isNotBlank()) appendLine("Son ABS 0x27 Seed: $absSeedHex")
        }
        rootCauseContext = if (rootCauseInsights.isEmpty()) "" else rootCauseInsights.take(4).joinToString("\n")
    }

    private fun buildServiceReference(question: String): String {
        val codeRegex = Regex("\\b[PCBU][0-9A-F]{4}\\b", RegexOption.IGNORE_CASE)
        val fromQuestion = codeRegex.findAll(question).map { it.value.uppercase(Locale.US) }.toList()
        val fromActive = activeFaultCodes.flatMap { codeRegex.findAll(it).map { m -> m.value.uppercase(Locale.US) }.toList() }
        val allCodes = (fromQuestion + fromActive).distinct().take(3)

        if (allCodes.isEmpty()) {
            return "Soruda veya aktif taramada standart P/C/B/U kodu bulunmadı."
        }

        return buildString {
            for (code in allCodes) {
                val yamaha = YamahaFaultCodes.find(code)
                if (yamaha != null) {
                    appendLine("Kod: ${yamaha.code} — ${yamaha.title}")
                    appendLine("Nedenler: ${yamaha.possibleCauses.take(3).joinToString("; ")}")
                    appendLine("Kontroller: ${yamaha.checks.take(2).joinToString("; ")}")
                    continue
                }
                val title = DtcDatabase.title(code)
                if (!title.startsWith("Üreticiye özel")) {
                    appendLine("Kod: $code — $title")
                    appendLine("Nedenler: ${DtcDatabase.causes(code).take(3).joinToString("; ")}")
                    appendLine("Kontroller: ${DtcDatabase.checks(code).take(2).joinToString("; ")}")
                } else {
                    appendLine("Kod: $code — Yerel kütüphanede doğrulanmış açıklama yok.")
                }
            }
        }.trim()
    }

    fun ask(
        question: String,
        onResponse: (String) -> Unit
    ) {
        executor.execute {
            try {
                val activeConversation = conversation
                    ?: throw IllegalStateException(
                        "Yapay zekâ henüz başlatılmadı. Model dosyasını kontrol edin."
                    )

                val serviceReference = buildServiceReference(question)
                val fullQuestion = buildString {
                    appendLine("GÜNCEL TEŞHİS DURUMU:")
                    appendLine(ecuContext.trim())
                    appendLine(absContext.trim())
                    if (rootCauseContext.isNotBlank()) {
                        appendLine("KÖK NEDEN KORELASYONU:")
                        appendLine(rootCauseContext)
                    }
                    appendLine("İLGİLİ TEKNİK REFERANS:")
                    appendLine(serviceReference)
                    appendLine("KULLANICININ SORUSU:")
                    appendLine(question)
                }.trim()

                val response = activeConversation.sendMessage(
                    fullQuestion,
                    thinkingConfig = ThinkingConfig(enableThinking = false)
                )
                // Bazı LiteRT-LM model şablonları metni contents yerine
                // final/answer kanalında döndürebilir. İkisini de kontrol et.
                val contentAnswer = response.contents.toString().trim()
                val channelAnswer = sequenceOf("final", "answer", "response", "output")
                    .mapNotNull { response.channels[it] }
                    .firstOrNull { it.isNotBlank() }
                    .orEmpty()
                val rawAnswer = contentAnswer.ifBlank { channelAnswer }
                android.util.Log.i(
                    "SeyfiBrain",
                    "Qwen yanıtı: ${rawAnswer.take(1200)} | içerikBoş=${contentAnswer.isBlank()} | kanallar=${response.channels.keys}"
                )

                // Qwen3 bazı yapılandırmalarda düşünme kanalını metinle birlikte döndürebilir.
                // Kullanıcıya yalnızca son yanıtı göster; ham iç muhakemeyi gösterme.
                val answer = rawAnswer
                    .substringAfter("</think>", rawAnswer)
                    .replace(Regex("<think>[\\s\\S]*?</think>", RegexOption.IGNORE_CASE), "")
                    .replace(Regex("</?think>", RegexOption.IGNORE_CASE), "")
                    .trim()
                    .ifBlank { "Bu konuda güvenilir bir yanıt oluşturamadım. Soruyu biraz daha açık anlatır mısınız?" }

                mainHandler.post {
                    onResponse(answer)
                }

            } catch (e: Exception) {
                mainHandler.post {
                    onResponse(
                        "Usta şu anda cevap üretemedi: ${e.message}"
                    )
                }
            }
        }
    }

    fun close() {
        ready = false

        executor.execute {
            try {
                conversation?.close()
                conversation = null

                engine?.close()
                engine = null

            } catch (_: Exception) {
            } finally {
                executor.shutdown()
            }
        }
    }
}
