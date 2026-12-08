/* No credential or grant code in URLs, browser storage, or the transcript. */
(()=>{
 const box=$('#nativeOpenRouter'),form=$('#orGrant'),status=$('#orState'),link=$('#orLink');
 const start=$('#orBegin'),disconnect=$('#orDisconnect'),submit=form.querySelector('button');
 for(const field of [$('#connectionSource'),$('#setForm').elements.llm_backend])field.add(new Option('OpenRouter · akun','openrouter'));
 let flow='',generation=0;
 function reset(){flow='';form.hidden=true;form.elements.code.value='';link.removeAttribute('href')}
 async function refresh(){
  const current=++generation;
  try{const d=await api('/api/openrouter');if(current!==generation||flow)return;
   start.disabled=d.connected;disconnect.disabled=d.connected?!d.owned:!d.active;
   status.textContent=d.connected?(d.active?'OpenRouter terhubung sebagai sumber default.':'Akun terhubung; bukan sumber default.')+' Model: '+d.model+(d.owned?'':' · Login dikelola sesi lain.'):d.active?'Sesi berakhir. Login ulang atau pilih Putuskan untuk memulihkan sumber lama.':'Belum terhubung.';
   form.elements.model.value=d.model;
  }catch(e){status.textContent=e.message}
 }
 box.ontoggle=()=>{if(box.open&&!flow)refresh()};
 start.onclick=async()=>{++generation;start.disabled=true;reset();try{
  const d=await api('/api/openrouter/start',{method:'POST',body:{}});link.href=d.url;flow=d.flow;form.hidden=false;disconnect.disabled=false;
  status.textContent='Buka tautan dan salin kode dalam lima menit. Kembali ke tab ini untuk menyelesaikan login.';link.focus();
 }catch(e){status.textContent=e.message}finally{start.disabled=false}};
 form.onsubmit=async e=>{e.preventDefault();++generation;submit.disabled=start.disabled=disconnect.disabled=true;const code=form.elements.code.value.trim();form.elements.code.value='';try{
  await api('/api/openrouter/finish',{method:'POST',body:{flow,code,model:form.elements.model.value.trim()}});reset();aiDraftMode='openrouter';
  await refresh();if(setupGuide.classList.contains('hidden'))await loadAI();else status.textContent+=' Klik Simpan & uji koneksi untuk menyelesaikan setup.';disconnect.focus();
 }catch(err){reset();start.disabled=false;disconnect.disabled=false;status.textContent=err.message;start.focus()}finally{submit.disabled=false}};
 disconnect.onclick=async()=>{++generation;disconnect.disabled=true;try{
  await api('/api/openrouter/disconnect',{method:'POST',body:{}});reset();aiDraftMode='';await refresh();status.textContent='Kunci lokal dilepas. Untuk menonaktifkan kunci provider, cabut di pengaturan OpenRouter.';
  if(setupGuide.classList.contains('hidden'))await loadAI();start.focus();
 }catch(e){disconnect.disabled=false;status.textContent=e.message}};
})();
