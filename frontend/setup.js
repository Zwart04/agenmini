/* Explicit presets and host setup; no extra client dependencies. */
const setupExtra=document.createElement('section');setupExtra.className='compact-section';
setupExtra.innerHTML=`<label class="toggle-row"><input type="checkbox" id="setupBotTemplates">Tambahkan template tim bot</label><p class="hint">Orchestrator selalu menjadi bot awal. Template menambahkan spesialis; skill, ingatan dan harness mengikuti pilihan terpisah di atas.</p><label>Sandi web baru (opsional)<input class="inp" id="setupPassword" type="password" autocomplete="new-password" minlength="8" maxlength="200"></label><label>Ulangi sandi<input class="inp" id="setupPasswordConfirm" type="password" autocomplete="new-password"></label><p class="hint">Kosongkan untuk mempertahankan sandi pemasangan. Mengganti sandi akan meminta login ulang.</p><label id="setupSwapRow" class="hidden">Swap VPS<select class="inp" id="setupSwap"><option value="0">Tidak menambah swap</option><option value="2">Tambah 2 GB</option><option value="4">Tambah 4 GB</option><option value="8">Tambah 8 GB</option></select></label><p class="hint" id="setupSwapHint"></p>`;
document.getElementById('setupDone').before(setupExtra);
document.getElementById('setupProfile').addEventListener('change',()=>{document.getElementById('setupBotTemplates').checked=document.getElementById('setupProfile').value==='template'});
// Fresh setup asks for the source first; existing connection forms keep their IDs.
const setupGuide=$('#setupGuide'),setupTitle=setupGuide.querySelector('h3'),setupIntro=setupGuide.querySelector('p');
setupTitle.textContent='Mulai dengan AI pilihan Anda';setupIntro.textContent='Pilih Lokal atau Online. Bot, harness dan pilihan lain tersedia di pengaturan lanjutan.';
const setupAdvanced=document.createElement('details');setupAdvanced.className='preference-detail';setupAdvanced.id='setupAdvanced';const setupAdvancedLabel=document.createElement('summary');setupAdvancedLabel.textContent='Lanjutan · harness, template, sandi & swap';setupAdvanced.append(setupAdvancedLabel);
for(const child of [...setupGuide.children])if(![setupTitle,setupIntro,$('#setupDone')].includes(child))setupAdvanced.append(child);
setupGuide.insertBefore(setupAdvanced,$('#setupDone'));
$('#setupProfile').value='template';$('#setupHarness').value='assisted';$('#setupBotTemplates').checked=false;
const setupWizard=document.createElement('div');setupWizard.id='setupWizard';
setupWizard.innerHTML=`<p class="setup-step" id="setupStepLabel">1 · Pilih sumber AI</p><div class="setup-source-grid"><button type="button" class="setup-source" data-setup-source="local" aria-pressed="false"><b>AI Lokal</b><span>Model berjalan di mesin Anda. Tidak memakai kuota provider online.</span></button><button type="button" class="setup-source" data-setup-source="online" aria-pressed="false"><b>AI Online</b><span>Hubungkan akun provider atau API key Anda.</span></button></div><section id="setupConnection" class="hidden"><div id="setupOnlineMethods" class="setup-source-grid hidden"><button type="button" class="setup-source" data-setup-method="gateway" aria-pressed="false"><b>Login akun / gateway</b><span>Pilih provider, login OAuth atau masukkan key, lalu pilih model.</span></button><button type="button" class="setup-source" data-setup-method="direct" aria-pressed="false"><b>API langsung</b><span>Masukkan URL /v1, API key, dan ID model dari provider.</span></button></div><div id="setupEndpoint" class="hidden"><label>URL model / API<input id="setupApiUrl" class="inp" type="url" placeholder="http://127.0.0.1:8080/v1"></label><label>API key (jika diperlukan)<input id="setupApiKey" class="inp" type="password" autocomplete="off"></label><button type="button" class="btn" id="setupDetect">Deteksi model lokal</button><p class="hint" id="setupDetectStatus" role="status"></p><label>ID model<input id="setupApiModel" class="inp" placeholder="ID model yang dilaporkan server/provider" list="setupDetectedModels"></label><datalist id="setupDetectedModels"></datalist></div><div id="setupManagedLocal" class="hidden"><label>Model lokal<select id="setupLocalChoice" class="inp"></select></label><p class="hint">Unduhan baru dimulai setelah Anda menyimpan pilihan. Status pemuatan ditampilkan setelah itu.</p></div><p id="setupConnectionHint" class="hint"></p></section><p id="setupConnectionResult" class="hint" role="status" aria-live="polite"></p>`;
setupGuide.insertBefore(setupWizard,setupAdvanced);$('#setupDone').textContent='Simpan & uji koneksi';$('#setupDone').disabled=true;
const nativeChoice=document.createElement('button');nativeChoice.type='button';nativeChoice.className='setup-source';nativeChoice.dataset.setupMethod='openrouter';nativeChoice.textContent='Login langsung dengan OpenRouter';$('#setupOnlineMethods').prepend(nativeChoice);
const setupResume=document.createElement('button');setupResume.type='button';setupResume.className='btn hidden';setupResume.id='setupResume';setupResume.textContent='Uji koneksi yang sudah disimpan';setupWizard.append(setupResume);
setupResume.onclick=async()=>{setupResume.disabled=true;try{const data=await api('/api/setup'),test=await api('/api/ai/test',{method:'POST',body:{backend:data.engine}}),after=await api('/api/setup');if(!test.ok||!after.complete)throw Error('Koneksi belum terverifikasi. Simpan dan uji pilihan koneksi kembali.');setupGuide.classList.add('hidden');renderSetupWizard();await refreshBots();go('chat');toast('Koneksi tersimpan sudah teruji.')}catch(e){$('#setupConnectionResult').textContent=e.message}finally{setupResume.disabled=false}};
const setupState={source:'',method:'',managed:false,initialised:false,gatewaySelected:''};
$('#routerModel').addEventListener('change',()=>{setupState.gatewaySelected=$('#routerModel').value});
const setupConnectionNodes=[...setupGuide.parentElement.children].filter(n=>n!==setupGuide&&!['NAV','SPAN','H2','P'].includes(n.tagName));
function renderSetupWizard(){
 const active=!setupGuide.classList.contains('hidden'),gateway=setupState.source==='online'&&setupState.method==='gateway';
 if(active)$('#aiMode').textContent=setupState.source?'Menunggu uji koneksi':'Belum dipilih';
 setupConnectionNodes.forEach(n=>n.classList.toggle('setup-muted',active&&!(gateway&&['routerPanel','routerHeading','routerStatus'].includes(n.id))));
 const nativeBox=$('#nativeOpenRouter');
 if(active&&setupState.method==='openrouter'){
  if(nativeBox.parentElement!==setupWizard)setupWizard.insertBefore(nativeBox,setupResume);
  nativeBox.classList.remove('setup-muted');nativeBox.open=true;
 }else if(nativeBox.parentElement===setupWizard){setupGuide.after(nativeBox);nativeBox.open=false}
 $('#setupConnection').classList.toggle('hidden',!setupState.source);$('#setupOnlineMethods').classList.toggle('hidden',setupState.source!=='online');
 const endpoint=setupState.method==='direct';$('#setupEndpoint').classList.toggle('hidden',!endpoint);$('#setupDetect').classList.toggle('hidden',setupState.source!=='local'||!endpoint);$('#setupManagedLocal').classList.toggle('hidden',setupState.method!=='managed');
 $$('[data-setup-source]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.setupSource===setupState.source)));$$('[data-setup-method]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.setupMethod===setupState.method)));
 $('#setupStepLabel').textContent=setupState.source?'2 · Hubungkan '+(setupState.source==='local'?'model lokal':'provider online'):'1 · Pilih sumber AI';
 $('#setupDone').disabled=!setupState.source||!setupState.method;
 $('#setupConnectionHint').textContent=gateway?'Hubungkan provider pada katalog di bawah, lalu pilih model. Layanan gratis tetap memiliki kuota dan pembatasan akses.':setupState.source==='local'&&endpoint?'Untuk desktop, jalankan server llama.cpp/Ollama lokal, lalu klik Deteksi model lokal. Belum ada unduhan atau koneksi model yang diklaim berhasil.':endpoint?'Gunakan endpoint dan ID model persis dari provider Anda. Key hanya disimpan di aplikasi ini.':'';
 if(window.refreshDesignControls)refreshDesignControls();
}
async function syncSetupWizard(){
 if(setupGuide.classList.contains('hidden')){renderSetupWizard();return}
 const data=await api('/api/setup');setupState.managed=data.managed_runtime;
 setupResume.classList.toggle('hidden',!data.needs_connection_test);
 if(!setupState.initialised){setupState.initialised=true;if(data.agent.profile!=='pending'){$('#setupProfile').value=data.agent.profile;$('#setupHarness').value=data.agent.harness;if(window.harnessHints)harnessHints()}}
 renderSetupWizard();
}
$$('[data-setup-source]').forEach(b=>b.onclick=async()=>{
 setupState.source=b.dataset.setupSource;setupState.method=setupState.source==='local'?(setupState.managed?'managed':'direct'):'';$('#setupConnectionResult').textContent='';
 if(setupState.source==='local'){
  $('#setupApiUrl').value='http://127.0.0.1:8080/v1';$('#setupApiModel').value='';$('#setupApiKey').value='';
  if(setupState.managed){try{const d=await api('/api/local-models');$('#setupLocalChoice').replaceChildren(...d.models.filter(m=>m.fits).map(m=>new Option(m.name+(m.id===d.recommended?' · Rekomendasi':''),m.id)));if(d.recommended)$('#setupLocalChoice').value=d.recommended;if(!$('#setupLocalChoice').options.length)$('#setupConnectionResult').textContent='Belum ada model yang cocok dengan RAM. Pilih Online atau tambah kapasitas mesin.'}catch(e){$('#setupConnectionResult').textContent=e.message}}
 }
 renderSetupWizard();
});
$$('[data-setup-method]').forEach(b=>b.onclick=async()=>{setupState.method=b.dataset.setupMethod;$('#setupConnectionResult').textContent='';renderSetupWizard();if(setupState.method==='gateway'){aiDraftMode='router';await loadAI();renderSetupWizard()}else{$('#setupApiUrl').value='';$('#setupApiModel').value='';$('#setupApiKey').value=''}});
$('#setupDetect').onclick=async()=>{const b=$('#setupDetect');b.disabled=true;$('#setupDetectStatus').textContent='Memeriksa server model lokal…';try{const data=await api('/api/setup/local-models',{method:'POST',body:{url:$('#setupApiUrl').value,api_key:$('#setupApiKey').value}});$('#setupDetectedModels').replaceChildren(...data.models.map(id=>new Option(id,id)));if(data.models.length)$('#setupApiModel').value=data.models[0];$('#setupDetectStatus').textContent=data.models.length?data.models.length+' model dilaporkan server lokal.':'Server belum memuat model.';if(window.refreshDesignControls)refreshDesignControls()}catch(e){$('#setupDetectStatus').textContent=e.message}finally{b.disabled=false}};
const beforeSetupAI=loadAI;loadAI=async function(){await beforeSetupAI();await syncSetupWizard()};
document.getElementById('setupDone').onclick=async()=>{
 const password=$('#setupPassword').value;if(password!==$('#setupPasswordConfirm').value)return toast('Kedua sandi harus sama.');
 const b=$('#setupDone'),result=$('#setupConnectionResult');b.disabled=true;b.classList.add('is-loading');result.textContent='Menyimpan pilihan AI…';
 try{
  if(!setupState.source||!setupState.method)throw Error('Pilih AI Lokal atau Online dan cara koneksinya dahulu.');
  const model=setupState.method==='openrouter'?'':setupState.method==='managed'?$('#setupLocalChoice').value:setupState.method==='gateway'?$('#routerModel').value:$('#setupApiModel').value;
  if(setupState.method==='gateway'&&(!setupState.gatewaySelected||model!==setupState.gatewaySelected))throw Error('Pilih model secara jelas pada daftar gateway sebelum menguji koneksi.');
  await api('/api/setup',{method:'POST',body:{source:setupState.source,connection:setupState.method,url:$('#setupApiUrl').value,api_key:$('#setupApiKey').value,model,local_model:model,profile:$('#setupProfile').value,harness:$('#setupHarness').value,full_access:$('#setupFullAccess').checked,bot_templates:$('#setupBotTemplates').checked,password,swap_gb:Number($('#setupSwap').value)}});
  $('#setupPassword').value='';$('#setupPasswordConfirm').value='';
  if(password){location.reload();return}
  if(setupState.method==='managed'&&!(await api('/api/runtime')).ready){result.textContent='Model sedang disiapkan. Tunggu status siap, lalu klik Simpan & uji koneksi untuk memeriksa jawabannya.';aiDraftMode='local';await loadAI();renderSetupWizard();return}
  result.textContent='Menguji jawaban nyata dari model…';
  const test=await api('/api/ai/test',{method:'POST',body:{backend:setupState.method==='openrouter'?'openrouter':setupState.method==='managed'?'local':setupState.method==='gateway'?'router':'online',model}});
  if(!test.ok)throw Error('Model merespons, tetapi pemeriksaan instruksi belum lulus. Coba model lain atau ulangi uji.');
  setupGuide.classList.add('hidden');renderSetupWizard();await refreshBots();go('chat');toast('Koneksi model teruji. Orchestrator siap digunakan.');
 }catch(e){result.textContent=e.message+' Pilihan tersimpan tetap bisa diperbaiki di sini.';result.setAttribute('role','alert')}
 finally{b.classList.remove('is-loading');renderSetupWizard()}
};

const templateDescriptions={asisten:'Bantuan umum, berkas dan pengingat.',riset:'Riset web dan ringkasan dengan sumber.',pengingat:'Pengingat dan jadwal rutin.',teknisi:'Coding, perintah dan pemeriksaan server.',trading:'Analisis pasar dan simulasi, tanpa transaksi.',sosmed:'Strategi konten dan kalender publikasi.',copywriter:'Caption, naskah dan draf email.',desainer:'Desain antarmuka, brief dan kode.',reviewer:'Pemeriksaan hasil, sumber dan angka.'};
const templatesButton=document.createElement('button');templatesButton.type='button';templatesButton.className='btn';templatesButton.id='chooseBotTemplates';templatesButton.textContent='Template bot';document.getElementById('addBot').before(templatesButton);
const botTemplates=document.createElement('div');botTemplates.className='modal hidden';botTemplates.id='botTemplatesModal';
botTemplates.setAttribute('role','dialog');botTemplates.setAttribute('aria-modal','true');botTemplates.setAttribute('aria-label','Template tim bot');
botTemplates.innerHTML='<form id="botTemplatesForm"><h3>Template tim bot</h3><p class="hint">Pilih spesialis yang dibutuhkan. Bot yang sudah ada tidak ditimpa; tidak menambahkan skill atau ingatan.</p><div id="botTemplateItems" class="checks"></div><div class="row"><button class="btn pri">Tambahkan pilihan</button><button type="button" class="btn" id="closeBotTemplates">Batal</button></div></form>';document.body.append(botTemplates);
templatesButton.onclick=async()=>{try{const data=await api('/api/bot-templates');document.getElementById('botTemplateItems').innerHTML=data.items.map(b=>`<label><input type="checkbox" value="${esc(b.id)}" ${b.installed?'disabled':''}><span><b>${esc(b.name)}${b.installed?' · tersedia':''}</b><small class="hint">${esc(templateDescriptions[b.id]||b.persona.slice(0,90))}</small></span></label>`).join('');botTemplates.classList.remove('hidden');botTemplates.querySelector('input:not(:disabled),button').focus()}catch(e){sayError(e)}};
function closeBotTemplateModal(){botTemplates.classList.add('hidden');templatesButton.focus()}
document.getElementById('closeBotTemplates').onclick=closeBotTemplateModal;
botTemplates.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();closeBotTemplateModal()}if(e.key==='Tab'){const items=Array.from(botTemplates.querySelectorAll('button,input')).filter(n=>!n.disabled);const first=items[0],last=items.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}}});
document.getElementById('botTemplatesForm').onsubmit=async e=>{e.preventDefault();try{const ids=Array.from(botTemplates.querySelectorAll('input:checked')).map(i=>i.value);const data=await api('/api/bot-templates',{method:'POST',body:{ids}});botTemplates.classList.add('hidden');await loadBots();toast(data.added.length+' template bot ditambahkan.')}catch(e){sayError(e)}};
const hostPanel=document.createElement('section');hostPanel.className='group compact-section';hostPanel.innerHTML='<h4>RAM & swap VPS</h4><div class="group-b"><p class="hint" id="hostResourceInfo">Membaca hardware…</p><label>Tambahkan swap<select class="inp" id="hostSwap"><option value="0">Pertahankan tanpa perubahan</option><option value="2">2 GB</option><option value="4">4 GB</option><option value="8">8 GB</option></select></label><button type="button" class="btn" id="hostSwapSave">Gunakan pilihan swap</button><p class="hint" id="hostResourceStatus" role="status"></p></div>';document.getElementById('setForm').append(hostPanel);
let hostPoll=null;
async function loadHostSetup(){
 clearTimeout(hostPoll);if(document.hidden)return;
 try{const s=await api('/api/host-setup');hostPanel.classList.toggle('hidden',!s.managed);$('#setupSwapRow').classList.toggle('hidden',!s.managed);const recommendation=s.recommended_swap_gb?`Rekomendasi: swap ${s.recommended_swap_gb} GB.`:s.swap_mb?'Swap sudah ada; tidak diubah.':'Tidak perlu menambah swap.';const note=`RAM ${(s.ram_mb/1024).toFixed(1)} GB · swap ${(s.swap_mb/1024).toFixed(1)} GB. ${recommendation} Swap memakai disk, lebih lambat dari RAM, dan tidak menaikkan batas container.`;$('#setupSwapHint').textContent=s.managed?note:'Swap dikelola oleh sistem operasi. Windows menggunakan virtual memory sistem.';$('#hostResourceInfo').textContent=note;$('#hostResourceStatus').textContent=s.pending?'Menunggu supervisor saat aplikasi senggang…':s.result.message||'';$('#hostSwapSave').disabled=s.pending;if(s.pending)hostPoll=setTimeout(loadHostSetup,4000)}catch(e){$('#hostResourceStatus').textContent='Menunggu aplikasi selesai restart…';hostPoll=setTimeout(loadHostSetup,4000)}
}
document.getElementById('hostSwapSave').onclick=async()=>{const size=Number($('#hostSwap').value);if(!size)return toast('Swap tetap dipertahankan.');if(!await uiConfirm(`Tambahkan swap ${size} GB di disk VPS? Swap yang sudah tersedia tidak akan diubah.`))return;try{await api('/api/host-setup',{method:'POST',body:{swap_gb:size}});await loadHostSetup();toast('Permintaan swap dikirim ke supervisor.')}catch(e){sayError(e)}};
async function prepareHarnessMemory(id){if(!await uiConfirm('Siapkan batas RAM container 2 GB untuk CLI asli? Aplikasi akan restart saat senggang, lalu mencoba pemasangan kembali. Data dan model lama dipertahankan.'))return;try{await api('/api/host-setup',{method:'POST',body:{harness_memory:true,retry:id}});await loadHostSetup();await loadHarnesses();toast('Supervisor menyiapkan container. Ini tidak mengunduh bobot model.')}catch(e){sayError(e)}}
const beforeHostSettings=loadSettings;loadSettings=async function(){await beforeHostSettings();await loadHostSetup()};
document.addEventListener('visibilitychange',()=>{if(document.hidden)clearTimeout(hostPoll);else loadHostSetup()});loadHostSetup();if(window.refreshDesignControls)refreshDesignControls();
