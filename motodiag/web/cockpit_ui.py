# -*- coding: utf-8 -*-
"""MOTO DIAG PRO v2.0 — Karanlık Tema Pro Diagnostik Kokpit Web Arayüzü.

Tamamen çevrimdışı çalışabilir (harici CDN olmasa dahi Socket.IO polling/fallback
ve saf CSS/SVG göstergelerle kırılmaz).
"""

COCKPIT_HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MOTO DIAG PRO v2 · J2534 + Viecar + ABS Seed-Key</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.5/socket.io.min.js" onerror="window._noSocketCdn=true"></script>
<style>
:root{
  --bg:#060a12;--panel:#0d1422;--panel2:#121c2e;--border:#23324d;
  --cyan:#00e5ff;--blue:#2979ff;--green:#00e676;--red:#ff2e55;--amber:#ffb300;--purple:#b388ff;
  --text:#e6f0ff;--muted:#889bb8;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;font-size:14px}
.topbar{display:flex;justify-content:space-between;align-items:center;padding:12px 20px;background:#04070e;border-bottom:2px solid var(--red);flex-wrap:wrap;gap:10px}
.brand{display:flex;align-items:center;gap:12px}
.brand h1{margin:0;font-size:20px;letter-spacing:2px;color:#fff}
.brand .badge{background:rgba(0,229,255,.15);border:1px solid var(--cyan);color:var(--cyan);padding:3px 8px;border-radius:4px;font-size:11px;font-weight:700}
.status-pills{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.pill{padding:6px 12px;border-radius:20px;font-size:12px;font-weight:700;font-family:Consolas,monospace;background:var(--panel2);border:1px solid var(--border)}
.pill.ok{border-color:var(--green);color:var(--green)}
.pill.warn{border-color:var(--amber);color:var(--amber)}
.pill.err{border-color:var(--red);color:var(--red)}
.nav{display:flex;gap:6px;padding:10px 16px;background:#090f1b;border-bottom:1px solid var(--border);overflow-x:auto}
.nav button{background:var(--panel);border:1px solid var(--border);color:var(--muted);padding:9px 15px;border-radius:6px;cursor:pointer;font-weight:700;font-size:13px;white-space:nowrap;transition:.15s}
.nav button:hover{color:#fff;border-color:var(--cyan)}
.nav button.active{color:#000;background:var(--cyan);border-color:var(--cyan)}
.nav button.abs-tab.active{background:var(--red);color:#fff;border-color:var(--red)}
.wrap{max-width:1440px;margin:18px auto;padding:0 16px 40px}
.tab{display:none}.tab.active{display:block}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.grid4{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
@media(max-width:1050px){.grid2,.grid3,.grid4{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;margin-bottom:16px}
.card.accent-red{border-color:#5a1e2c}.card.accent-cyan{border-color:#174c63}.card.accent-amber{border-color:#5c4514}.card.accent-green{border-color:#145233}
.card h2,.card h3{margin:0 0 12px;font-size:15px;letter-spacing:.6px;text-transform:uppercase;color:var(--cyan);display:flex;align-items:center;justify-content:space-between;gap:8px}
.card.accent-red h2,.card.accent-red h3{color:#ff5c7c}
.card.accent-amber h2,.card.accent-amber h3{color:var(--amber)}
.card.accent-green h2,.card.accent-green h3{color:var(--green)}
label{display:block;font-size:11px;color:var(--muted);text-transform:uppercase;font-weight:700;margin:8px 0 4px}
input,select,textarea{width:100%;padding:9px 11px;background:var(--panel2);color:var(--text);border:1px solid var(--border);border-radius:6px;font-family:inherit;font-size:13px}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--cyan)}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}
.btn{padding:9px 15px;border-radius:6px;border:1px solid var(--cyan);background:rgba(0,229,255,.12);color:var(--cyan);font-weight:700;cursor:pointer;font-size:13px;transition:.15s}
.btn:hover{background:var(--cyan);color:#000}
.btn.red{border-color:var(--red);color:var(--red);background:rgba(255,46,85,.12)}.btn.red:hover{background:var(--red);color:#fff}
.btn.green{border-color:var(--green);color:var(--green);background:rgba(0,230,118,.12)}.btn.green:hover{background:var(--green);color:#000}
.btn.amber{border-color:var(--amber);color:var(--amber);background:rgba(255,179,0,.12)}.btn.amber:hover{background:var(--amber);color:#000}
.btn.purple{border-color:var(--purple);color:var(--purple);background:rgba(179,136,255,.12)}.btn.purple:hover{background:var(--purple);color:#000}
.btn.sm{padding:6px 10px;font-size:12px}
.btn:disabled{opacity:.38;cursor:not-allowed}
.mono{font-family:Consolas,'Courier New',monospace}
pre.out{background:#050810;border:1px solid #1a253b;border-radius:6px;padding:10px;color:#8ef5b4;font-family:Consolas,monospace;font-size:12px;max-height:260px;overflow:auto;white-space:pre-wrap;word-break:break-word;margin:8px 0 0}
.metric{background:var(--panel2);border:1px solid var(--border);border-radius:8px;padding:12px}
.metric .k{font-size:11px;color:var(--muted);font-weight:700;text-transform:uppercase}
.metric .v{font-size:28px;font-weight:900;font-family:Consolas,monospace;margin-top:4px;color:var(--cyan)}
.metric .sub{font-size:11px;color:var(--muted);margin-top:3px}
.rpm-leds{display:flex;gap:3px;height:14px;margin-bottom:12px}
.rpm-leds .led{flex:1;background:#192235;border-radius:2px}
.rpm-leds .led.g{background:var(--green);box-shadow:0 0 8px var(--green)}
.rpm-leds .led.y{background:var(--amber);box-shadow:0 0 8px var(--amber)}
.rpm-leds .led.r{background:var(--red);box-shadow:0 0 8px var(--red)}
.finding{border-left:4px solid var(--cyan);background:var(--panel2);padding:10px 12px;border-radius:6px;margin-bottom:8px}
.finding.critical{border-color:var(--red);background:rgba(255,46,85,.08)}
.finding.warning{border-color:var(--amber);background:rgba(255,179,0,.08)}
.seed-box{background:#050c18;border:2px solid var(--amber);border-radius:8px;padding:12px;margin:10px 0}
.seed-hex{font-size:22px;font-weight:900;letter-spacing:3px;color:var(--amber);font-family:Consolas,monospace}
table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
th,td{border:1px solid var(--border);padding:7px 9px;text-align:left}
th{background:#0b1322;color:var(--cyan);text-transform:uppercase;font-size:11px}
tr.sec-row{background:rgba(255,179,0,.14);color:#ffe082;font-weight:700}
.chat-box{background:#050912;border:1px solid var(--border);border-radius:8px;padding:12px;height:360px;overflow-y:auto;display:flex;flex-direction:column;gap:10px}
.msg{padding:10px 12px;border-radius:8px;max-width:90%;white-space:pre-wrap;line-height:1.5}
.msg.user{align-self:flex-end;background:rgba(41,121,255,.22);border:1px solid var(--blue)}
.msg.bot{align-self:flex-start;background:var(--panel2);border:1px solid var(--cyan)}
.toast-wrap{position:fixed;top:14px;right:14px;z-index:9999;display:flex;flex-direction:column;gap:8px}
.toast{background:#121f36;border-left:4px solid var(--cyan);color:#fff;padding:11px 16px;border-radius:6px;box-shadow:0 6px 20px rgba(0,0,0,.5);max-width:380px;font-size:13px}
.toast.err{border-color:var(--red)}.toast.ok{border-color:var(--green)}.toast.warn{border-color:var(--amber)}
.note{background:rgba(255,179,0,.08);border:1px solid #6b4f13;border-left:4px solid var(--amber);padding:10px 12px;border-radius:6px;color:#f5d07a;font-size:12px;line-height:1.5;margin:8px 0}
</style>
</head>
<body>
<div class="toast-wrap" id="toasts"></div>

<div class="topbar">
  <div class="brand">
    <h1>MOTO DIAG PRO</h1>
    <span class="badge">v2.0 · J2534 + VIECAR + ABS SEED-KEY + AI</span>
  </div>
  <div class="status-pills">
    <span class="pill warn" id="pill-conn">BAĞLI DEĞİL</span>
    <span class="pill" id="pill-abs">ABS: BEKLİYOR</span>
    <span class="pill" id="pill-vbatt">AKÜ: — V</span>
    <span class="pill" id="pill-risk">RİSK: 0/100</span>
  </div>
</div>

<div class="nav">
  <button class="active" onclick="openTab('connect', this)">🔌 BAĞLANTI &amp; ARAÇ</button>
  <button class="abs-tab" onclick="openTab('abs', this)">🛑 ABS ECU &amp; 🔑 SEED-KEY</button>
  <button onclick="openTab('sniffer', this)">📡 PASİF CAN &amp; KEY SNIFFER</button>
  <button onclick="openTab('engine', this)">📊 MOTOR ECU &amp; CANLI VERİ</button>
  <button onclick="openTab('ai', this)">🧠 SEYFİ USTA PRO AI</button>
  <button onclick="openTab('workshop', this)">📒 ATÖLYE HAFIZASI &amp; RAPOR</button>
</div>

<div class="wrap">

<!-- ==================== 1. BAĞLANTI & ARAÇ ==================== -->
<div id="tab-connect" class="tab active">
  <div class="grid2">
    <div class="card accent-cyan">
      <h2>🔌 Bağlantı Yöneticisi (Genişletilebilir Donanım Katmanı)
        <button class="btn sm" onclick="discoverAdapters()">🔍 ADAPTÖR TARA</button>
      </h2>
      <label>Bağlantı Tipi</label>
      <select id="conn_type" onchange="onConnTypeChange()">
        <option value="j2534">J2534 PassThru (OpenPort / Scanmatik / Mongoose / VXDIAG)</option>
        <option value="viecar_wifi" selected>Viecar Wi-Fi / ELM327 TCP (192.168.0.10:35000)</option>
        <option value="elm_serial">USB / Bluetooth ELM327 (COM / Seri Port)</option>
        <option value="python_can">CAN Arayüzü (PCAN / Kvaser / SocketCAN / SLCAN)</option>
      </select>

      <div id="cfg-viecar">
        <label>Viecar Wi-Fi IP:Port</label>
        <input id="viecar_target" value="192.168.0.10:35000" placeholder="192.168.0.10:35000">
      </div>

      <div id="cfg-j2534" style="display:none">
        <label>Kurulu J2534 Cihazı (Windows Registry)</label>
        <select id="j2534_select" onchange="document.getElementById('j2534_dll').value=this.value">
          <option value="">-- Adaptör Tara ile otomatik bul --</option>
        </select>
        <label>veya Manuel J2534 DLL Yolu (.dll)</label>
        <input id="j2534_dll" placeholder="C:\Windows\System32\op20pt64.dll veya smj2534.dll">
        <label>CAN Bit Hızı (Bitrate)</label>
        <select id="j2534_bitrate"><option value="500000" selected>500 kbps (Standart Motosiklet CAN)</option><option value="250000">250 kbps</option></select>
      </div>

      <div id="cfg-serial" style="display:none">
        <label>COM / Seri Port</label>
        <input id="serial_port" placeholder="COM4 veya /dev/ttyUSB0">
        <label>Baudrate</label>
        <select id="serial_baud"><option value="38400">38400</option><option value="115200" selected>115200</option><option value="500000">500000</option></select>
      </div>

      <div id="cfg-can" style="display:none">
        <label>python-can Arayüzü</label>
        <select id="can_iface"><option value="pcan">PCAN</option><option value="kvaser">Kvaser</option><option value="slcan">SLCAN</option><option value="socketcan">SocketCAN</option></select>
        <label>Kanal</label>
        <input id="can_channel" value="PCAN_USBBUS1" placeholder="PCAN_USBBUS1 / can0">
        <label>Bitrate</label>
        <select id="can_bitrate"><option value="500000" selected>500000</option><option value="250000">250000</option></select>
      </div>

      <div class="row">
        <button class="btn green" onclick="connectTransport()">⚡ BAĞLAN</button>
        <button class="btn red" onclick="disconnectTransport()">🔌 BAĞLANTIYI KES</button>
        <button class="btn sm" onclick="refreshTransportInfo()">ℹ BİLGİ YENİLE</button>
      </div>
      <div id="discovered-list" style="margin-top:10px"></div>
      <pre class="out" id="conn-output">Henüz aktif adaptör bağlantısı yok. J2534 veya Viecar Wi-Fi seçip BAĞLAN'a basın.</pre>
    </div>

    <div class="card">
      <h2>🏍️ Motosiklet &amp; Servis Kayıt Profili</h2>
      <div class="grid2">
        <div>
          <label>Marka</label>
          <select id="veh_brand">
            <option value="yamaha">Yamaha</option><option value="honda">Honda</option>
            <option value="kawasaki">Kawasaki</option><option value="suzuki">Suzuki</option>
            <option value="bmw">BMW Motorrad</option><option value="ktm">KTM</option>
            <option value="ducati">Ducati</option><option value="triumph">Triumph</option>
            <option value="diger">Diğer</option>
          </select>
        </div>
        <div><label>Model</label><input id="veh_model" value="NMAX 155 / R25" placeholder="Örn. NMAX 155, MT-09, NC750X"></div>
        <div><label>Model Yılı</label><input id="veh_year" type="number" value="2022" min="1995" max="2030"></div>
        <div><label>Plaka / Şasi (VIN)</label><input id="veh_plate" placeholder="34 EFE 01"></div>
        <div><label>Müşteri Adı</label><input id="veh_customer" placeholder="İsteğe bağlı"></div>
        <div><label>Konnektör</label><select id="veh_conn"><option value="6pin">6-Pin Euro5 / CAN</option><option value="4pin">4-Pin Yamaha/Honda</option><option value="3pin">3-Pin K-Line</option><option value="obd16">16-Pin OBD-II</option></select></div>
      </div>
      <label>Müşteri Şikâyeti / Servis Notu</label>
      <textarea id="veh_complaint" rows="2" placeholder="Örn. ABS ışığı sönmüyor, fren hava alma / ABS key gerekiyor..."></textarea>
      <div class="row">
        <button class="btn" onclick="saveVehicleInfo()">✅ PROFİLİ KAYDET</button>
        <button class="btn purple" onclick="openTab('abs', document.querySelector('.abs-tab'))">🛑 ABS &amp; KEY EKRANINA GEÇ →</button>
      </div>
    </div>
  </div>
</div>

<!-- ==================== 2. ABS ECU & SEED-KEY LABORATUVARI ==================== -->
<div id="tab-abs" class="tab">
  <div class="grid2">
    <div class="card accent-red">
      <h2>🛑 ABS ECU Tarayıcı &amp; Modül Bağlantısı</h2>
      <div class="note">
        <b>Gerçek Donanım Modu:</b> Hem <b>J2534 PassThru (ISO15765)</b> hem de <b>Viecar Wi-Fi (ATSH/ATCRA)</b> üzerinden ABS kontrol ünitesine doğrudan UDS (ISO 14229) bağlantısı kurar.
      </div>
      <div class="row">
        <button class="btn red" onclick="discoverAbs(false)">🔎 ABS MODÜLÜNÜ OTOMATİK TARA</button>
        <button class="btn amber sm" onclick="discoverAbs(true)">🔬 GENİŞ TARAMA (0x700-0x7E7)</button>
      </div>
      <div id="abs-discovered" style="margin-top:10px"></div>

      <hr style="border-color:var(--border);margin:14px 0">
      <div class="grid3">
        <div>
          <label>Hazır ABS Profili</label>
          <select id="abs_preset" onchange="applyAbsPreset(this.value)">
            <option value="760:768">Bosch / Standart ABS (0x760 / 0x768)</option>
            <option value="7B0:7B8">Yamaha / ADVICS ABS (0x7B0 / 0x7B8)</option>
            <option value="720:728">Honda / Nissin ABS (0x720 / 0x728)</option>
            <option value="713:71B">Bosch Gen9 ABS/ESP (0x713 / 0x71B)</option>
            <option value="7A0:7A8">Continental MK60/100 (0x7A0 / 0x7A8)</option>
            <option value="740:748">ABS / IMU (0x740 / 0x748)</option>
            <option value="7D0:7D8">Şasi / ABS (0x7D0 / 0x7D8)</option>
            <option value="7E2:7EA">İkincil ECU / ABS (0x7E2 / 0x7EA)</option>
            <option value="7E0:7E8">Motor ECU Referans (0x7E0 / 0x7E8)</option>
          </select>
        </div>
        <div><label>TX CAN ID (HEX)</label><input id="abs_tx" value="760" class="mono"></div>
        <div><label>RX CAN ID (HEX)</label><input id="abs_rx" value="768" class="mono"></div>
      </div>
      <div class="grid2">
        <div><label>CAN ID Tipi</label><select id="abs_ext"><option value="0">11-bit Standart CAN</option><option value="1">29-bit Extended CAN</option></select></div>
        <div><label>Bitrate</label><select id="abs_bitrate"><option value="500000">500 kbps</option><option value="250000">250 kbps</option></select></div>
      </div>
      <div class="row">
        <button class="btn green" onclick="connectAbs()">🔌 ABS MODÜLÜNE BAĞLAN</button>
        <button class="btn" onclick="readAbsDtcs()">🔍 ABS ARIZA OKU (0x19)</button>
        <button class="btn red" onclick="clearAbsDtcs()">🗑 ABS ARIZA SİL (0x14)</button>
      </div>
      <pre class="out" id="abs-status-out">ABS bağlantısı bekleniyor. Önce Bağlantı sekmesinden J2534 veya Viecar Wi-Fi açın.</pre>
      <div id="abs-dtc-list" style="margin-top:10px"></div>
    </div>

    <div class="card accent-amber">
      <h2>🔑 ABS SecurityAccess (0x27) Seed-Key Laboratuvarı
        <button class="btn sm amber" onclick="scanSecurityLevels()">🛡 SEVİYE TARA (GÜVENLİ)</button>
      </h2>
      <div class="note">
        <b>Lockout Koruması Aktif:</b> Seviye tarama yalnızca salt-okunur <code>RequestSeed (0x27 tek)</code> gönderir; asla tahmin key denemez. Yanlış key (NRC <code>0x35</code>) sonrası ardışık 2 hatada ECU kilidini önlemek için gönderimi durdurur.
      </div>
      <div class="grid2">
        <div>
          <label>Teşhis Oturumu (0x10)</label>
          <select id="sec_session">
            <option value="3" selected>0x03 Extended Diagnostic Session</option>
            <option value="2">0x02 Programming Session</option>
            <option value="1">0x01 Default Session</option>
          </select>
        </div>
        <div>
          <label>SecurityAccess Seviyesi (Tek Sayı)</label>
          <select id="sec_level">
            <option value="1" selected>Level 0x01 (SendKey 0x02)</option>
            <option value="3">Level 0x03 (SendKey 0x04)</option>
            <option value="5">Level 0x05 (SendKey 0x06)</option>
            <option value="7">Level 0x07 (SendKey 0x08)</option>
            <option value="17">Level 0x11 (SendKey 0x12)</option>
            <option value="19">Level 0x13 (SendKey 0x14)</option>
            <option value="33">Level 0x21 (SendKey 0x22)</option>
            <option value="97">Level 0x61 (SendKey 0x62)</option>
          </select>
        </div>
      </div>

      <div class="row">
        <button class="btn amber" onclick="requestAbsSeed()">🔑 1. SEED AL (0x27 RequestSeed)</button>
        <button class="btn sm" onclick="resetLockoutGuard()">↺ Korumayı Sıfırla</button>
      </div>

      <div class="seed-box">
        <div style="font-size:11px;color:var(--muted);text-transform:uppercase;font-weight:700">ALINAN CANLI ABS SEED (HEX)</div>
        <div class="seed-hex" id="live-seed-hex">— — — —</div>
        <div style="font-size:12px;color:var(--muted);margin-top:4px" id="lockout-status">Lockout Koruması: Hazır (0/2 hata)</div>
      </div>

      <label>2. Key Sağlayıcı (Manuel / Python Eklenti / Windows DLL)
        <a href="#" onclick="loadSeedKeyProviders();return false;" style="color:var(--cyan);margin-left:8px">↻ Eklentileri Yenile</a>
      </label>
      <select id="key_provider" onchange="onProviderChange()"></select>

      <div id="prov-manual">
        <label>Hesaplanan KEY (HEX)</label>
        <input id="manual_key_hex" class="mono" placeholder="Örn. A1 B2 C3 D4">
      </div>
      <div id="prov-dll" style="display:none">
        <label>Windows Seed-Key DLL Yolu (GenerateKeyEx / GenerateKeyExOpt)</label>
        <input id="seedkey_dll_path" placeholder="C:\SeedKey\Bosch_ABS_SeedKey.dll">
        <label>ECU Varyant Adı (Opsiyonel)</label>
        <input id="seedkey_variant" placeholder="Örn. ABS9M">
      </div>

      <div class="row">
        <button class="btn green" onclick="sendAbsKey(false)">🔓 3. KEY GÖNDER &amp; KİLİDİ AÇ (0x27 SendKey)</button>
        <button class="btn purple sm" onclick="sendAbsKey(true)">⚡ Taze Seed Al + Otomatik Aç</button>
      </div>
      <pre class="out" id="sec-output">Seed-Key geçmişi burada görünecek.</pre>
    </div>
  </div>

  <div class="grid2">
    <div class="card">
      <h3>🧬 Özel ABS DID Okuyucu (0x22)</h3>
      <div class="row" style="margin-top:0">
        <input id="abs_did_hex" value="F190" class="mono" style="max-width:140px" placeholder="F190">
        <button class="btn sm" onclick="readCustomDid()">📖 DID OKU</button>
        <button class="btn sm" onclick="document.getElementById('abs_did_hex').value='F187';readCustomDid()">F187 Parça No</button>
        <button class="btn sm" onclick="document.getElementById('abs_did_hex').value='F189';readCustomDid()">F189 Yazılım</button>
        <button class="btn sm" onclick="document.getElementById('abs_did_hex').value='F191';readCustomDid()">F191 Donanım</button>
      </div>
      <pre class="out" id="did-output">—</pre>
    </div>

    <div class="card">
      <h3>⚙️ Onaylı ABS Rutin Kontrolü (0x31 — Hava Alma / Pompa Testi)</h3>
      <div class="grid3">
        <div><label>Rutin ID (HEX)</label><input id="routine_id" value="FF01" class="mono"></div>
        <div><label>Alt Fonksiyon</label><select id="routine_sub"><option value="1">0x01 Başlat</option><option value="2">0x02 Durdur</option><option value="3">0x03 Sonuç Oku</option></select></div>
        <div><label>Opsiyon (HEX)</label><input id="routine_opt" class="mono" placeholder="İsteğe bağlı"></div>
      </div>
      <div class="row">
        <button class="btn red sm" onclick="runAbsRoutine()">⚠ ONAYLI RUTİN GÖNDER (0x31)</button>
      </div>
      <pre class="out" id="routine-output">Not: Çoğu ABS modülü 0x31 rutinleri için önce yukarıdan 0x27 SecurityAccess kilidinin açılmasını ister.</pre>
    </div>
  </div>
</div>

<!-- ==================== 3. PASİF CAN & SEED-KEY SNIFFER ==================== -->
<div id="tab-sniffer" class="tab">
  <div class="card accent-cyan">
    <h2>📡 Pasif CAN Bus &amp; UDS / Seed-Key Yakalayıcı (Sniffer)</h2>
    <div class="note">
      Orijinal servis cihazı (OEM Tester) motosiklete bağlıyken <b>J2534</b> veya <b>Viecar Wi-Fi</b> ile CAN hattını pasif dinleyin.
      ISO-TP çerçeveleri canlı birleştirilir; <b>0x27 RequestSeed → 0x67 SEED → 0x27 KEY → 0x67 UNLOCKED</b> çiftleri otomatik yakalanıp kasaya kaydedilir!
    </div>
    <div class="grid3">
      <div><label>CAN Bitrate</label><select id="sniff_bitrate"><option value="500000" selected>500 kbps</option><option value="250000">250 kbps</option></select></div>
      <div><label>CAN ID Filtresi (Opsiyonel, virgülle HEX)</label><input id="sniff_filter" class="mono" placeholder="Örn. 760,768 veya boş=Tümü"></div>
      <div class="row" style="align-items:flex-end;height:100%">
        <button class="btn green" onclick="startSniffer()">▶ DİNLEMEYİ BAŞLAT</button>
        <button class="btn red" onclick="stopSniffer()">⏹ DURDUR &amp; PROFİL ÇIKAR</button>
      </div>
    </div>
  </div>

  <div class="grid2">
    <div class="card accent-amber">
      <h3>🔑 Otomatik Yakalanan Seed-Key Çiftleri</h3>
      <table>
        <thead><tr><th>TX → RX</th><th>Seviye</th><th>SEED</th><th>KEY</th><th>Durum</th></tr></thead>
        <tbody id="sniff-pairs-body"><tr><td colspan="5" style="color:var(--muted)">Henüz Seed-Key yakalanmadı...</td></tr></tbody>
      </table>
    </div>
    <div class="card">
      <h3>📜 Canlı Çözümlenen UDS Trafiği</h3>
      <pre class="out" id="sniff-uds-log" style="max-height:340px">Sniffer başlatıldığında UDS (0x10 / 0x22 / 0x27 / 0x19 / 0x31) trafiği burada akacak...</pre>
    </div>
  </div>
</div>

<!-- ==================== 4. MOTOR ECU & CANLI VERİ ==================== -->
<div id="tab-engine" class="tab">
  <div class="card">
    <h2>📊 Canlı Motor Telemetrisi &amp; Sensör Trendleri
      <div>
        <button class="btn sm green" onclick="startLiveTelemetry()">▶ CANLI VERİ BAŞLAT</button>
        <button class="btn sm red" onclick="stopLiveTelemetry()">⏹ DURDUR</button>
      </div>
    </h2>
    <div class="rpm-leds" id="rpm-leds"></div>
    <div class="grid4">
      <div class="metric"><div class="k">Motor Devri</div><div class="v" id="m_rpm">—</div><div class="sub">RPM</div></div>
      <div class="metric"><div class="k">Gaz Kelebeği (TPS)</div><div class="v" id="m_tps">—</div><div class="sub">%</div></div>
      <div class="metric"><div class="k">Soğutma Suyu (ECT)</div><div class="v" id="m_temp">—</div><div class="sub">°C</div></div>
      <div class="metric"><div class="k">Akü / ECU Voltajı</div><div class="v" id="m_volt">—</div><div class="sub">Volt</div></div>
      <div class="metric"><div class="k">Emme Basıncı (MAP)</div><div class="v" id="m_map">—</div><div class="sub">kPa</div></div>
      <div class="metric"><div class="k">Kısa Yakıt Trimi (STFT)</div><div class="v" id="m_stft">—</div><div class="sub">%</div></div>
      <div class="metric"><div class="k">Uzun Yakıt Trimi (LTFT)</div><div class="v" id="m_ltft">—</div><div class="sub">%</div></div>
      <div class="metric"><div class="k">Oksijen (O2) / Avans</div><div class="v" id="m_o2">—</div><div class="sub">V · °</div></div>
    </div>
  </div>

  <div class="grid2">
    <div class="card accent-red">
      <h2>🔍 Motor Arıza Kodları &amp; Mode 02 Freeze Frame</h2>
      <div class="row" style="margin-top:0">
        <button class="btn red" onclick="scanEngineDtc()">🔍 MOTOR ARIZA + FREEZE FRAME TARA</button>
        <button class="btn amber" onclick="clearEngineDtc()">🗑 MOTOR ARIZA SİL (0x04)</button>
      </div>
      <pre class="out" id="eng-dtc-out">Henüz motor taraması yapılmadı.</pre>
      <pre class="out" id="eng-ff-out" style="color:#ffd54f">Mode 02 Freeze Frame: Bekleniyor...</pre>
    </div>

    <div class="card accent-cyan">
      <h2>🧠 Kök Neden Korelasyon Motoru (Motor + ABS Çapraz Analiz)
        <button class="btn sm" onclick="runRootCauseAnalysis()">⚡ ŞİMDİ ANALİZ ET</button>
      </h2>
      <div id="root-cause-box"><div style="color:var(--muted)">Tarama veya canlı veri sonrasında çoklu sensör füzyonu ve kök neden bulguları burada görünecek.</div></div>
    </div>
  </div>
</div>

<!-- ==================== 5. SEYFİ USTA PRO AI ==================== -->
<div id="tab-ai" class="tab">
  <div class="grid2">
    <div class="card accent-cyan" style="grid-column:span 2">
      <h2>🧠 Seyfi Usta Pro AI — Motor + ABS + Seed-Key + Atölye Uzmanı</h2>
      <div class="row" style="margin-top:0;margin-bottom:10px">
        <button class="btn sm" onclick="quickAsk('Mevcut tüm motor, ABS ve canlı sensör verilerini kök neden açısından analiz et')">⚡ Mevcut Verileri Analiz Et</button>
        <button class="btn sm amber" onclick="quickAsk('ABS Seed-Key (0x27) nasıl alınır ve lockout olmadan nasıl kilit açılır?')">🔑 ABS Seed-Key Rehberi</button>
        <button class="btn sm red" onclick="quickAsk('ABS lambası sönmüyor, C0031 ve U0121 için adım adım ne ölçmeliyim?')">🛑 ABS Arıza Adımları</button>
        <button class="btn sm green" onclick="quickAsk('Şarj sistemi, akü ve konjektör testi nasıl yapılır?')">🔋 Şarj / Konjektör Testi</button>
      </div>
      <div class="chat-box" id="ai-chat">
        <div class="msg bot">Merhaba ustam! Ben Seyfi Usta Pro. J2534 veya Viecar Wi-Fi ile bağlandığın Motor ECU, ABS modülü, 0x27 Seed-Key durumu, Freeze Frame ve geçmiş atölye vakalarının tamamını görerek teşhis koyuyorum. Sorunu yazabilir veya üstteki hızlı analiz butonlarına basabilirsin.</div>
      </div>
      <div class="row">
        <input id="ai-input" placeholder="Örn: C0020 ve P0562 birlikte geldi, neye bakayım? / 0x27 NRC 0x37 çıktı ne yapmalıyım?" onkeydown="if(event.key==='Enter')sendAi()">
        <button class="btn green" onclick="sendAi()">GÖNDER</button>
      </div>

      <details style="margin-top:12px">
        <summary style="cursor:pointer;color:var(--muted);font-size:12px">⚙ Opsiyonel Hibrit LLM Ayarı (Yerel Ollama / OpenAI-Uyumlu API — Boş bırakırsan %100 Çevrimdışı Uzman çalışır)</summary>
        <div class="grid3" style="margin-top:8px">
          <div><label>LLM Uç Noktası (URL)</label><input id="llm_url" placeholder="http://localhost:11434/api/chat"></div>
          <div><label>Model Adı</label><input id="llm_model" value="qwen2.5:7b"></div>
          <div><label>API Anahtarı (Opsiyonel)</label><input id="llm_key" type="password" placeholder="Yerel Ollama için boş bırakın"></div>
        </div>
        <button class="btn sm" style="margin-top:8px" onclick="saveLlmConfig()">💾 LLM AYARINI KAYDET</button>
      </details>
    </div>
  </div>
</div>

<!-- ==================== 6. ATÖLYE HAFIZASI & RAPOR ==================== -->
<div id="tab-workshop" class="tab">
  <div class="grid2">
    <div class="card accent-green">
      <h2>📒 Öğrenen Atölye — Çözülen Arıza Vakası Kaydet</h2>
      <p style="color:var(--muted);margin-top:0;font-size:12px">Çözdüğün arızaları buraya kaydet; benzer kod/belirti bir daha geldiğinde Seyfi Usta kendi atölye tecrübeni otomatik hatırlatsın.</p>
      <div class="grid2">
        <div><label>DTC Kodları</label><input id="case_dtcs" placeholder="Örn. C0031, P0171"></div>
        <div><label>Belirti / Şikâyet</label><input id="case_symptom" placeholder="Örn. ABS ışığı yanıyor, 20 km/h üstünde kesiyor"></div>
      </div>
      <label>Tespit Edilen Kök Neden</label>
      <input id="case_root" placeholder="Örn. Ön okuyucu halka 2.5 mm açılmış + kablo ezilmiş">
      <label>Uygulanan Çözüm</label>
      <input id="case_sol" placeholder="Örn. Sensör aralığı 0.8 mm ayarlandı, kablo onarıldı, ABS kodu silindi">
      <div class="row">
        <button class="btn green" onclick="saveRepairCase()">💾 VAKAYI ATÖLYE HAFIZASINA EKLE</button>
        <button class="btn" onclick="window.open('/report/latest','_blank')">📄 SON SERVİS RAPORUNU AÇ / YAZDIR</button>
      </div>
    </div>

    <div class="card">
      <h2>🔑 ABS Seed-Key Kasa Geçmişi
        <button class="btn sm" onclick="loadWorkshopData()">↻ YENİLE</button>
      </h2>
      <table>
        <thead><tr><th>Tarih</th><th>TX/RX</th><th>Seviye</th><th>SEED</th><th>KEY</th><th>Durum</th></tr></thead>
        <tbody id="ws-seed-body"><tr><td colspan="6" style="color:var(--muted)">Yükleniyor...</td></tr></tbody>
      </table>
    </div>
  </div>

  <div class="card">
    <h2>🕒 Son Tarama Oturumları &amp; Araç Geçmişi</h2>
    <table>
      <thead><tr><th>Tarih</th><th>Plaka / Müşteri</th><th>Motosiklet</th><th>Motor DTC</th><th>ABS DTC</th><th>Risk</th><th>Rapor</th></tr></thead>
      <tbody id="ws-sessions-body"><tr><td colspan="7" style="color:var(--muted)">Yükleniyor...</td></tr></tbody>
    </table>
  </div>
</div>

</div>

<script>
const socket = (typeof io !== 'undefined') ? io() : { on(){}, emit(){} };

function toast(msg, kind='ok'){
  const wrap = document.getElementById('toasts');
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(()=>{ el.style.opacity='0'; setTimeout(()=>el.remove(), 300); }, 4500);
}

async function api(url, body=null){
  const opts = body ? { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) } : { method:'GET' };
  const res = await fetch(url, opts);
  return await res.json();
}

function openTab(id, btn){
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  document.querySelectorAll('.nav button').forEach(b=>b.classList.remove('active'));
  document.getElementById('tab-'+id).classList.add('active');
  if(btn) btn.classList.add('active');
  if(id==='abs') loadSeedKeyProviders();
  if(id==='workshop') loadWorkshopData();
}

function onConnTypeChange(){
  const t = document.getElementById('conn_type').value;
  document.getElementById('cfg-viecar').style.display = t==='viecar_wifi' ? 'block':'none';
  document.getElementById('cfg-j2534').style.display = t==='j2534' ? 'block':'none';
  document.getElementById('cfg-serial').style.display = t==='elm_serial' ? 'block':'none';
  document.getElementById('cfg-can').style.display = t==='python_can' ? 'block':'none';
}

async function discoverAdapters(){
  toast('J2534, Viecar Wi-Fi ve USB portları taranıyor...', 'warn');
  const data = await api('/api/transports/discover');
  const jSel = document.getElementById('j2534_select');
  jSel.innerHTML = '<option value="">-- J2534 Cihazı Seçin --</option>';
  (data.j2534_devices||[]).forEach(d=>{
    const opt = document.createElement('option');
    opt.value = d.dll_path;
    opt.textContent = `${d.name} [${d.arch}] ${d.compatible ? '✓' : '⚠ MİMARİ FARKLI'}`;
    jSel.appendChild(opt);
  });
  const box = document.getElementById('discovered-list');
  if(!data.candidates || !data.candidates.length){
    box.innerHTML = '<div class="note">Otomatik cihaz bulunamadı. Viecar Wi-Fi ağına bağlı olduğunuzdan veya J2534 sürücüsünün kurulu olduğundan emin olun.</div>';
    return;
  }
  box.innerHTML = data.candidates.map(c=>`
    <div class="row" style="justify-content:space-between;background:var(--panel2);padding:8px 10px;border-radius:6px;border:1px solid var(--border)">
      <span><b>${c.label}</b> <span class="mono" style="color:var(--muted)">(${c.target})</span></span>
      <button class="btn sm green" onclick="quickPickAdapter('${c.transport_type}','${c.target.replace(/\\/g,'\\\\')}')">SEÇ</button>
    </div>`).join('');
  toast(`${data.candidates.length} bağlantı adayı bulundu.`, 'ok');
}

function quickPickAdapter(type, target){
  document.getElementById('conn_type').value = type;
  onConnTypeChange();
  if(type==='viecar_wifi') document.getElementById('viecar_target').value = target;
  if(type==='j2534') document.getElementById('j2534_dll').value = target;
  if(type==='elm_serial') document.getElementById('serial_port').value = target;
}

async function connectTransport(){
  const type = document.getElementById('conn_type').value;
  const payload = { transport_type: type };
  if(type==='viecar_wifi') payload.target = document.getElementById('viecar_target').value;
  if(type==='j2534'){ payload.dll_path = document.getElementById('j2534_dll').value; payload.bitrate = parseInt(document.getElementById('j2534_bitrate').value); }
  if(type==='elm_serial'){ payload.port = document.getElementById('serial_port').value; payload.baudrate = parseInt(document.getElementById('serial_baud').value); }
  if(type==='python_can'){ payload.interface = document.getElementById('can_iface').value; payload.channel = document.getElementById('can_channel').value; payload.bitrate = parseInt(document.getElementById('can_bitrate').value); }

  document.getElementById('conn-output').textContent = 'Bağlanılıyor...';
  const res = await api('/api/transports/connect', payload);
  document.getElementById('conn-output').textContent = JSON.stringify(res, null, 2);
  updateConnPill(res.ok, res.info);
  toast(res.message || (res.ok?'Bağlandı':'Hata'), res.ok?'ok':'err');
}

async function disconnectTransport(){
  const res = await api('/api/transports/disconnect', {});
  document.getElementById('conn-output').textContent = res.message;
  updateConnPill(false, null);
  toast('Bağlantı kapatıldı.', 'warn');
}

async function refreshTransportInfo(){
  const res = await api('/api/transports/info');
  document.getElementById('conn-output').textContent = JSON.stringify(res, null, 2);
  updateConnPill(res.connected, res.info);
}

function updateConnPill(ok, info){
  const p = document.getElementById('pill-conn');
  if(ok && info){
    p.className = 'pill ok';
    p.textContent = `ONLINE · ${info.transport_type.toUpperCase()}`;
    if(info.battery_voltage) document.getElementById('pill-vbatt').textContent = `AKÜ: ${info.battery_voltage} V`;
  }else{
    p.className = 'pill err';
    p.textContent = 'BAĞLI DEĞİL';
  }
}

async function saveVehicleInfo(){
  const payload = {
    brand: document.getElementById('veh_brand').value,
    model: document.getElementById('veh_model').value,
    year: parseInt(document.getElementById('veh_year').value)||2022,
    plate: document.getElementById('veh_plate').value,
    customer: document.getElementById('veh_customer').value,
    connector: document.getElementById('veh_conn').value,
    complaint: document.getElementById('veh_complaint').value,
  };
  const res = await api('/api/vehicle', payload);
  toast(res.ok ? 'Araç & servis profili kaydedildi.' : res.message, res.ok?'ok':'err');
}

// ---- ABS & SEED-KEY ----
function applyAbsPreset(val){
  const [tx, rx] = val.split(':');
  document.getElementById('abs_tx').value = tx;
  document.getElementById('abs_rx').value = rx;
}

async function discoverAbs(fullRange){
  document.getElementById('abs-status-out').textContent = fullRange ? 'Geniş CAN aralığı taranıyor (0x700-0x7E7)...' : 'Bilinen motosiklet ABS CAN adresleri taranıyor...';
  const res = await api('/api/abs/discover', {
    brand: document.getElementById('veh_brand').value,
    bitrate: parseInt(document.getElementById('abs_bitrate').value),
    include_full_range: fullRange
  });
  document.getElementById('abs-status-out').textContent = res.message + '\n' + JSON.stringify(res.modules||[], null, 2);
  const box = document.getElementById('abs-discovered');
  if(!res.ok || !(res.modules||[]).length){
    box.innerHTML = '<div class="note">Yanıt veren ABS modülü bulunamadı. Kontak açık mı ve doğru CAN pinine bağlı mı kontrol edin.</div>';
    return;
  }
  box.innerHTML = res.modules.map(m=>`
    <div class="row" style="justify-content:space-between;background:var(--panel2);padding:8px 10px;border-radius:6px;border:1px solid var(--red)">
      <div><b>${m.name}</b> · <span class="mono">${m.address.tx_id}→${m.address.rx_id}</span> · Tedarikçi: <b>${m.vendor}</b></div>
      <button class="btn sm green" onclick="pickAbsAddr('${m.address.tx_id.replace('0x','')}','${m.address.rx_id.replace('0x','')}')">BAĞLAN</button>
    </div>`).join('');
  toast(`${res.modules.length} kontrol ünitesi bulundu!`, 'ok');
}

function pickAbsAddr(tx, rx){
  document.getElementById('abs_tx').value = tx;
  document.getElementById('abs_rx').value = rx;
  connectAbs();
}

async function connectAbs(){
  const res = await api('/api/abs/connect', {
    tx_id: document.getElementById('abs_tx').value,
    rx_id: document.getElementById('abs_rx').value,
    extended: document.getElementById('abs_ext').value === '1',
    bitrate: parseInt(document.getElementById('abs_bitrate').value),
  });
  document.getElementById('abs-status-out').textContent = JSON.stringify(res, null, 2);
  const p = document.getElementById('pill-abs');
  if(res.ok){
    p.className = 'pill ok';
    p.textContent = `ABS: ${res.profile.address.tx_id} (${res.profile.vendor})`;
    if(res.lockout_guard) renderLockout(res.lockout_guard);
    toast(res.message, 'ok');
  }else{
    p.className = 'pill err'; p.textContent = 'ABS: YANIT YOK';
    toast(res.message, 'err');
  }
}

async function readAbsDtcs(){
  const res = await api('/api/abs/dtcs/read', {});
  document.getElementById('abs-status-out').textContent = res.message;
  const box = document.getElementById('abs-dtc-list');
  if(!res.ok){ box.innerHTML = `<div class="note">${res.message}</div>`; toast(res.message,'err'); return; }
  if(!res.dtcs.length){ box.innerHTML = '<div class="finding">✅ ABS ECU temiz — kayıtlı arıza kodu bulunmadı.</div>'; toast(res.message,'ok'); return; }
  box.innerHTML = res.dtcs.map(d=>`
    <div class="finding critical">
      <b>${d.full_code}</b> — ${d.description}
      <div style="font-size:11px;color:var(--amber);margin-top:3px">Durum: ${d.status.summary} (${d.status.raw})</div>
    </div>`).join('');
  toast(res.message, 'warn');
  runRootCauseAnalysis();
}

async function clearAbsDtcs(){
  if(!confirm('Kontak AÇIK ve motor KAPALI mı?\nABS arıza kodları 0x14 ile silinip yeniden okunarak doğrulanacak.')) return;
  const res = await api('/api/abs/dtcs/clear', {});
  document.getElementById('abs-status-out').textContent = JSON.stringify(res, null, 2);
  toast(res.message, res.ok?'ok':'err');
  if(res.ok) document.getElementById('abs-dtc-list').innerHTML = '<div class="finding">✅ ABS arızaları silindi ve doğrulandı.</div>';
}

async function loadSeedKeyProviders(){
  const res = await api('/api/abs/seedkey/providers');
  const sel = document.getElementById('key_provider');
  sel.innerHTML = '';
  (res.providers||[]).forEach(p=>{
    const opt = document.createElement('option');
    opt.value = p.id;
    opt.textContent = `${p.name} — ${p.description}`;
    sel.appendChild(opt);
  });
  onProviderChange();
}

function onProviderChange(){
  const v = document.getElementById('key_provider').value;
  document.getElementById('prov-manual').style.display = v==='manual' ? 'block':'none';
  document.getElementById('prov-dll').style.display = v==='dll' ? 'block':'none';
}

function renderLockout(g){
  if(!g) return;
  const el = document.getElementById('lockout-status');
  el.textContent = `Lockout Koruması: ${g.reason} (${g.failed_attempts}/${g.max_consecutive_failures} hata)`;
  el.style.color = g.can_send_key ? 'var(--green)' : 'var(--red)';
}

async function scanSecurityLevels(){
  document.getElementById('sec-output').textContent = 'Güvenlik seviyeleri salt-okunur RequestSeed ile taranıyor...';
  const res = await api('/api/abs/seedkey/scan_levels', {});
  document.getElementById('sec-output').textContent = JSON.stringify(res, null, 2);
  if(res.lockout_guard) renderLockout(res.lockout_guard);
  if(res.supported_levels && res.supported_levels.length){
    const first = res.supported_levels[0];
    document.getElementById('live-seed-hex').textContent = first.seed_hex || '00 00 (AÇIK)';
    document.getElementById('sec_level').value = String(first.level_int);
  }
  toast(res.message, res.supported_levels && res.supported_levels.length ? 'ok':'warn');
}

async function requestAbsSeed(){
  const level = parseInt(document.getElementById('sec_level').value);
  const session = parseInt(document.getElementById('sec_session').value);
  const res = await api('/api/abs/seedkey/request_seed', { level, session_type: session });
  document.getElementById('sec-output').textContent = JSON.stringify(res, null, 2);
  if(res.lockout_guard) renderLockout(res.lockout_guard);
  if(res.ok){
    document.getElementById('live-seed-hex').textContent = res.seed_hex || '00 00';
    toast(res.message, 'ok');
  }else{
    toast(res.message, 'err');
  }
}

async function sendAbsKey(fresh){
  const level = parseInt(document.getElementById('sec_level').value);
  const provider_id = document.getElementById('key_provider').value;
  const seed_hex = document.getElementById('live-seed-hex').textContent.replace(/[^0-9A-Fa-f]/g,'');
  const res = await api('/api/abs/seedkey/unlock', {
    level,
    provider_id,
    seed_hex,
    manual_key_hex: document.getElementById('manual_key_hex').value,
    dll_path: document.getElementById('seedkey_dll_path').value,
    variant: document.getElementById('seedkey_variant').value,
    request_fresh_seed: fresh
  });
  document.getElementById('sec-output').textContent = JSON.stringify(res, null, 2);
  if(res.lockout_guard) renderLockout(res.lockout_guard);
  toast(res.message, res.ok?'ok':'err');
}

async function resetLockoutGuard(){
  const res = await api('/api/abs/seedkey/reset_guard', {});
  renderLockout(res.lockout_guard);
  toast('Lockout sayacı sıfırlandı.', 'warn');
}

async function readCustomDid(){
  const res = await api('/api/abs/did', { did: document.getElementById('abs_did_hex').value });
  document.getElementById('did-output').textContent = JSON.stringify(res, null, 2);
}

async function runAbsRoutine(){
  const rid = document.getElementById('routine_id').value;
  if(!confirm(`DİKKAT! ABS ECU'ya aktif RoutineControl (0x31, Rutin 0x${rid}) gönderilecek.\nMotosiklet sabit, kontak açık ve prosedür doğrulanmış mı?`)) return;
  const res = await api('/api/abs/routine', {
    routine_id: rid,
    subfunction: parseInt(document.getElementById('routine_sub').value),
    option_hex: document.getElementById('routine_opt').value,
    confirmed: true
  });
  document.getElementById('routine-output').textContent = JSON.stringify(res, null, 2);
  toast(res.message, res.ok?'ok':'err');
}

// ---- PASİF CAN SNIFFER ----
async function startSniffer(){
  const rawFilter = document.getElementById('sniff_filter').value.trim();
  const filterIds = rawFilter ? rawFilter.split(',').map(x=>parseInt(x.trim(),16)).filter(n=>!isNaN(n)) : [];
  document.getElementById('sniff-uds-log').textContent = 'Pasif CAN dinleme başlatılıyor...\n';
  const res = await api('/api/sniffer/start', { bitrate: parseInt(document.getElementById('sniff_bitrate').value), filter_ids: filterIds });
  toast(res.message, res.ok?'ok':'err');
}

async function stopSniffer(){
  const res = await api('/api/sniffer/stop', {});
  toast(res.message, res.ok?'ok':'warn');
  if(res.profile){
    document.getElementById('sniff-uds-log').textContent += '\n--- ÇIKARILAN PROFİL ---\n' + JSON.stringify(res.profile, null, 2);
  }
}

socket.on('sniffer_uds', ev=>{
  const log = document.getElementById('sniff-uds-log');
  log.textContent = `[${ev.can_id}] ${ev.summary}\n` + log.textContent.slice(0, 12000);
});
socket.on('sniffer_seed_key', pair=>{
  toast(`🔑 Seed-Key yakalandı! ${pair.tx_id}→${pair.rx_id} Lv ${pair.level}`, 'warn');
  refreshSniffPairs();
});
async function refreshSniffPairs(){
  const res = await api('/api/sniffer/status');
  const tbody = document.getElementById('sniff-pairs-body');
  const pairs = (res.profile && res.profile.captured_seed_key_pairs) || [];
  if(!pairs.length) return;
  tbody.innerHTML = pairs.map(p=>`
    <tr class="sec-row">
      <td class="mono">${p.tx_id}→${p.rx_id}</td>
      <td class="mono">${p.level}</td>
      <td class="mono">${p.seed_hex}</td>
      <td class="mono">${p.key_hex||'—'}</td>
      <td>${p.unlocked===true?'✅ AÇILDI':(p.unlocked===false?'❌ '+(p.nrc||'HATA'):'⏳ Bekliyor')}</td>
    </tr>`).join('');
}

// ---- MOTOR ECU & TELEMETRİ ----
(function initLeds(){
  const box = document.getElementById('rpm-leds');
  for(let i=0;i<36;i++){ const d=document.createElement('div'); d.className='led'; box.appendChild(d); }
})();
function setRpmLeds(rpm){
  const leds = document.querySelectorAll('#rpm-leds .led');
  const n = Math.floor((Math.min(rpm,13000)/13000)*leds.length);
  leds.forEach((l,i)=>{ l.className='led' + (i<n ? (i>28?' r':(i>22?' y':' g')) : ''); });
}

async function startLiveTelemetry(){
  const res = await api('/api/engine/live/start', {});
  toast(res.message, res.ok?'ok':'err');
}
async function stopLiveTelemetry(){
  const res = await api('/api/engine/live/stop', {});
  toast(res.message, 'warn');
}
socket.on('telemetry', d=>{
  if(d.rpm!==undefined){ document.getElementById('m_rpm').textContent = Math.round(d.rpm); setRpmLeds(d.rpm); }
  if(d.tps!==undefined) document.getElementById('m_tps').textContent = d.tps;
  if(d.temp!==undefined) document.getElementById('m_temp').textContent = d.temp;
  if(d.volt!==undefined){ document.getElementById('m_volt').textContent = d.volt; document.getElementById('pill-vbatt').textContent = `AKÜ: ${d.volt} V`; }
  if(d.map!==undefined) document.getElementById('m_map').textContent = d.map;
  if(d.stft!==undefined) document.getElementById('m_stft').textContent = d.stft;
  if(d.ltft!==undefined) document.getElementById('m_ltft').textContent = d.ltft;
  if(d.o2!==undefined || d.timing!==undefined) document.getElementById('m_o2').textContent = `${d.o2??'—'}V · ${d.timing??'—'}°`;
});
socket.on('risk_score', d=>{
  const p = document.getElementById('pill-risk');
  p.textContent = `RİSK: ${d.score}/100`;
  p.className = 'pill ' + (d.score>=60?'err':(d.score>=30?'warn':'ok'));
});
socket.on('alert', d=> toast('⚠ ' + d.msg, 'err'));

async function scanEngineDtc(){
  document.getElementById('eng-dtc-out').textContent = 'Motor ECU (Mode 03/07/0A) + Mode 02 Freeze Frame okunuyor...';
  const res = await api('/api/engine/dtcs/scan', {});
  document.getElementById('eng-dtc-out').textContent = JSON.stringify({ ok:res.ok, codes:res.codes, message:res.message }, null, 2);
  document.getElementById('eng-ff-out').textContent = 'MODE 02 FREEZE FRAME:\n' + JSON.stringify(res.freeze_frame||{}, null, 2);
  if(res.analysis) renderFindings(res.analysis);
  toast(res.message, res.ok?'ok':'err');
}

async function clearEngineDtc(){
  if(!confirm('Motor kontağı AÇIK, motor KAPALI mı?\nMode 04 ile motor arızaları silinip doğrulama okuması yapılacak.')) return;
  const res = await api('/api/engine/dtcs/clear', {});
  document.getElementById('eng-dtc-out').textContent = JSON.stringify(res, null, 2);
  toast(res.message, res.ok?'ok':'err');
}

async function runRootCauseAnalysis(){
  const res = await api('/api/analysis/run');
  if(res.analysis) renderFindings(res.analysis);
}
function renderFindings(a){
  const p = document.getElementById('pill-risk');
  p.textContent = `RİSK: ${a.risk_score}/100`;
  p.className = 'pill ' + (a.risk_score>=60?'err':(a.risk_score>=30?'warn':'ok'));
  const box = document.getElementById('root-cause-box');
  if(!a.findings || !a.findings.length){
    box.innerHTML = '<div class="finding">✅ Kritik kök neden veya sensör tutarsızlığı tespit edilmedi.</div>';
    return;
  }
  box.innerHTML = a.findings.map(f=>`
    <div class="finding ${f.severity}">
      <b>[${f.severity.toUpperCase()}] ${f.title}</b>
      <div style="margin:4px 0">${f.explanation}</div>
      <div style="font-size:12px;color:var(--cyan)">Kontroller: ${(f.recommended_checks||[]).join(' · ')}</div>
    </div>`).join('');
}

// ---- SEYFİ USTA PRO AI ----
function quickAsk(text){ document.getElementById('ai-input').value = text; sendAi(); }
async function sendAi(){
  const inp = document.getElementById('ai-input');
  const q = inp.value.trim();
  if(!q) return;
  inp.value = '';
  const chat = document.getElementById('ai-chat');
  chat.innerHTML += `<div class="msg user">${q.replace(/</g,'&lt;')}</div>`;
  chat.scrollTop = chat.scrollHeight;
  const res = await api('/api/ai/ask', { question: q });
  const badge = res.mode === 'hybrid_llm' ? ' [HİBRİT LLM]' : ' [ÇEVRİMDIŞI UZMAN]';
  chat.innerHTML += `<div class="msg bot"><b style="color:var(--cyan)">SEYFİ USTA${badge}</b>\n${(res.answer||'Yanıt üretilemedi').replace(/</g,'&lt;')}</div>`;
  chat.scrollTop = chat.scrollHeight;
}
async function saveLlmConfig(){
  const res = await api('/api/ai/config', {
    endpoint: document.getElementById('llm_url').value,
    model: document.getElementById('llm_model').value,
    api_key: document.getElementById('llm_key').value
  });
  toast('AI modu güncellendi: ' + res.mode, 'ok');
}

// ---- ATÖLYE HAFIZASI ----
async function saveRepairCase(){
  const res = await api('/api/workshop/case', {
    brand: document.getElementById('veh_brand').value,
    model: document.getElementById('veh_model').value,
    year: parseInt(document.getElementById('veh_year').value)||0,
    dtcs: document.getElementById('case_dtcs').value,
    symptom: document.getElementById('case_symptom').value,
    root_cause: document.getElementById('case_root').value,
    solution: document.getElementById('case_sol').value,
  });
  toast(res.message, res.ok?'ok':'err');
  if(res.ok){ document.getElementById('case_symptom').value=''; document.getElementById('case_root').value=''; document.getElementById('case_sol').value=''; }
}

async function loadWorkshopData(){
  const res = await api('/api/workshop/summary');
  const sb = document.getElementById('ws-seed-body');
  sb.innerHTML = (res.seed_logs||[]).length ? res.seed_logs.map(r=>`
    <tr>
      <td>${r.created_at}</td><td class="mono">${r.tx_id}→${r.rx_id}</td>
      <td class="mono">${r.security_level}</td><td class="mono">${r.seed_hex}</td>
      <td class="mono">${r.key_hex||'—'}</td><td>${r.unlocked?'✅ AÇILDI':(r.nrc||'SEED')}</td>
    </tr>`).join('') : '<tr><td colspan="6" style="color:var(--muted)">Henüz Seed-Key kaydı yok.</td></tr>';

  const sess = document.getElementById('ws-sessions-body');
  sess.innerHTML = (res.sessions||[]).length ? res.sessions.map(s=>`
    <tr>
      <td>${s.created_at}</td><td>${s.plate||'—'} / ${s.customer||'—'}</td>
      <td>${s.brand} ${s.model} (${s.year||''})</td>
      <td class="mono">${(s.engine_dtcs||[]).join(', ')||'—'}</td>
      <td class="mono">${(s.abs_dtcs||[]).join(', ')||'—'}</td>
      <td><b>${s.risk_score}/100</b></td>
      <td><a href="/report/${s.id}" target="_blank" style="color:var(--cyan)">Rapor</a></td>
    </tr>`).join('') : '<tr><td colspan="7" style="color:var(--muted)">Henüz tarama oturumu yok.</td></tr>';
}

loadSeedKeyProviders();
</script>
</body>
</html>
"""
