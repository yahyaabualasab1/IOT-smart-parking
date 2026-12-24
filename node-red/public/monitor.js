const $=id=>document.getElementById(id)
const names={'park-01':'لوحة حساس P1','gate-01':'لوحة البوابات','cam-entrance-01':'كاميرا الدخول','cam-exit-01':'كاميرا الخروج',api:'خادم المواقف',broker:'اتصال الخادم بـ MQTT',mqtt:'اتصال Node-RED بـ MQTT',P1:'قراءة P1'}
const labels={online:'متصل',offline:'غير متصل',stale:'قراءة قديمة',unknown:'غير معروف',STALE:'انقطاع القراءة',UNKNOWN:'غير معروف',EMPTY:'فارغ',OCCUPIED:'مشغول',AVAILABLE:'متاح',BLOCKED:'غير متاح',RESERVED:'محجوز',OPEN:'مفتوحة',CLOSED:'مغلقة'}
const fault=v=>['offline','stale','STALE','UNKNOWN'].includes(v)
const label=v=>labels[v]||'بانتظار البيانات'
const pill=v=>'<span class="pill '+(v==='offline'?'bad':fault(v)?'warn':!v||v==='unknown'?'idle':'ok')+'">'+label(v)+'</span>'
const time=t=>new Date(t).toLocaleTimeString('en-GB',{hour12:false})
let data
function events(){
 if(!data)return
 const f=$('filter').value
 const list=data.events.filter(e=>f==='all'||(f==='faults'?fault(e.value):e.id==='P1'))
 $('events').innerHTML=list.map(e=>'<div class="event"><time>'+new Date(e.at).toLocaleDateString('en-GB',{day:'2-digit',month:'2-digit'})+' · '+time(e.at)+'</time><span>'+names[e.id]+(fault(e.prev)&&['online','EMPTY','OCCUPIED'].includes(e.value)?' · عادت الإشارة':'')+'</span>'+pill(e.value)+'</div>').join('')||'لا يوجد أحداث مطابقة'
}
$('filter').onchange=events
function draw(d){
 const s=d.state,ids=Object.keys(names).filter(k=>k!=='P1')
 const n=ids.filter(k=>s[k]==='online').length
 $('mode').textContent='Node-RED   /   قراءة فقط   /   '+({physical:'وضع الأجهزة',simulated:'محاكاة'}[d.mode]||'مصدر غير مؤكد')
 $('clock').textContent='آخر تحديث  '+time(d.now)
 $('total').textContent=n+' من '+ids.length
 $('deviceList').innerHTML=ids.map(k=>'<div class="device"><span>'+names[k]+'</span>'+pill(s[k])+'</div>').join('')
 $('gates').innerHTML=['entrance','exit'].map(k=>'<span>'+(k==='entrance'?'الدخول':'الخروج')+' · '+label(d.gates[k])+'</span>').join('')
 $('sensor').textContent=label(s.P1)
 $('last').textContent=d.lastReading?'آخر قراءة منذ '+Math.max(0,Math.floor((d.now-d.lastReading)/1000))+' ث':'لم تصل قراءة بعد'
 $('space').textContent=label(d.space)
 $('pct').textContent=d.percent===null?'—':d.percent+'٪'
 $('known').textContent=d.known?'تغطية '+(d.known/60000).toFixed(1)+' دقيقة من آخر ساعة':'لا توجد فترة قياس صالحة'
 $('count').textContent=d.known?d.entries:'—'
 $('chart').innerHTML=d.bins.map((v,i)=>'<i title="'+time(d.now-(60-i)*60000)+' · '+(v==null?'لا توجد بيانات':v+'٪')+'" '+(v==null?'':'style="background:linear-gradient(to top,#147b75 '+v+'%,#9ee1cc '+v+'%)"')+'></i>').join('')
 const msg=[]
 if(s.mqtt==='offline')msg.push('انقطع اتصال Node-RED بوسيط MQTT')
 if(s.api==='offline')msg.push('تعذّر الوصول لخادم المواقف')
 if(s.P1==='STALE')msg.push('لم تصل قراءة جديدة من P1 خلال 15 ثانية. حالة الإشغال غير مؤكدة.')
 if(s.P1==='UNKNOWN')msg.push('الحساس لا يستطيع تحديد حالة الموقف')
 if(d.disk==='error')msg.push('تعذّر حفظ السجل محلياً')
 if(n<ids.length)msg.push('راجع قائمة الاتصالات أدناه')
 $('alert').className=msg.length?'':'good'
 $('alert').textContent=msg.join(' · ')||(s.P1?'كل الأجهزة متصلة وقراءة الحساس حديثة':'بانتظار أول قراءة من الحساس')
 events()
}
async function update(){
 try{
  const response=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(4000)})
  if(!response.ok)throw Error()
  data=await response.json()
  draw(data);$('fail').hidden=true;document.body.classList.remove('lost')
 }catch{$('fail').hidden=false;document.body.classList.add('lost')}
 finally{setTimeout(update,2000)}
}
update()
