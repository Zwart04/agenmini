/* One shared room, independent of the private chat session and its model history. */
const teamEndpoint='/api/groups/team/messages';
const teamLog=$('#teamMessages'), teamTarget=$('#teamTarget'), teamText=$('#teamText');
const teamStatus={queued:'Dalam antrean',working:'Sedang menjawab',done:'Selesai',failed:'Gagal'};
let teamRead=null, teamTimer=null, teamSending=null, teamRoster='', teamActive=false;

function teamButtons(){
  teamTarget.disabled=teamTarget.options.length<2;
  $('#teamSend').disabled=!!teamSending||!teamTarget.value||!teamText.value.trim();
}
function renderTeamRoom({members,messages}){
  const roster=JSON.stringify(members);
  if(roster!==teamRoster){
    const selected=teamTarget.value;
    teamTarget.replaceChildren(new Option('Pilih anggota…',''),...members.map(m=>new Option(m.name,m.id)));
    if(members.some(m=>m.id===selected))teamTarget.value=selected;
    teamRoster=roster;
  }
  teamButtons();
  const nearEnd=teamLog.scrollHeight-teamLog.scrollTop-teamLog.clientHeight<32;
  const remaining=new Map([...teamLog.children].map(node=>[node.dataset.id,node]));
  messages.forEach((msg,index)=>{
    let row=remaining.get(msg.id);
    const author=!msg.target&&msg.status==='failed'?'Sistem · '+msg.author:msg.author;
    const heading=[author,msg.target?'untuk '+msg.target:'',teamStatus[msg.status]||''].filter(Boolean).join(' · ');
    if(!row){
      row=document.createElement('article'); row.dataset.id=msg.id;
      const label=document.createElement('strong'), body=document.createElement('p');
      label.textContent=heading; body.textContent=msg.text; row.append(label,body);
    }else{
      remaining.delete(msg.id);
      if(row.firstChild.textContent!==heading)row.firstChild.textContent=heading;
      if(row.lastChild.textContent!==msg.text)row.lastChild.textContent=msg.text;
    }
    if(teamLog.children[index]!==row)teamLog.insertBefore(row,teamLog.children[index]||null);
  });
  remaining.forEach(node=>node.remove());
  if(nearEnd)teamLog.scrollTop=teamLog.scrollHeight;
  return !members.length?'Belum ada anggota yang dapat menjawab.':!messages.length?'Belum ada pesan di grup ini.':'';
}
async function readTeamRoom(){
  clearTimeout(teamTimer); teamRead?.abort();
  const request=new AbortController(); teamRead=request;
  let delay=10000;
  try{
    const data=await api(teamEndpoint,{signal:request.signal});
    if(request.signal.aborted)return;
    const state=renderTeamRoom(data);
    if($('#teamReadState').textContent!==state)$('#teamReadState').textContent=state;
    if(data.messages.some(m=>['queued','working'].includes(m.status)))delay=3000;
  }catch(e){if(!request.signal.aborted)$('#teamReadState').textContent='Grup tidak dapat diperbarui: '+e.message}
  finally{if(teamRead===request){teamRead=null; if(teamActive)teamTimer=setTimeout(readTeamRoom,delay)}}
}
function syncTeamChat(){
  const visible=S.view==='office'&&selectedPageTabs.office==='office'&&!document.hidden&&!$('#app').classList.contains('hidden');
  if(visible===teamActive)return;
  teamActive=visible;
  if(visible){readTeamRoom();return}
  clearTimeout(teamTimer); teamRead?.abort(); teamRead=null;
}
function resetTeamChat(){
  syncTeamChat(); teamSending=null; teamRoster=''; teamLog.replaceChildren(); teamTarget.replaceChildren();
  teamText.value=''; $('#teamReadState').textContent=''; $('#teamSendState').textContent=''; teamButtons();
}
document.addEventListener('visibilitychange',syncTeamChat);
teamTarget.addEventListener('change',teamButtons);
teamText.addEventListener('input',teamButtons);
$('#teamForm').addEventListener('submit',async e=>{
  e.preventDefault();
  const draft=teamText.value,text=draft.trim(),target=teamTarget.value;
  if(!teamActive||teamSending||!text||!target)return;
  const send=Symbol(); teamSending=send; teamButtons(); $('#teamSendState').textContent='Mengirim…';
  try{
    await api(teamEndpoint,{method:'POST',body:{text,target}});
    if(teamSending!==send)return;
    if(teamText.value===draft)teamText.value='';
    $('#teamSendState').textContent='Pesan tersimpan.';
    if(teamActive)readTeamRoom();
  }catch(err){if(teamSending===send)$('#teamSendState').textContent='Gagal mengirim: '+err.message}
  finally{if(teamSending===send){teamSending=null; teamButtons()}}
});
