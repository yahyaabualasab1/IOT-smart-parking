'use strict'
const fs = require('node:fs')
const TOPIC = 'parking/v1/spaces/P1/telemetry'
const TTL = 15000, HOUR = 3600000
const ids = ['broker','park-01','gate-01','cam-entrance-01','cam-exit-01']
const valid = (s,list) => list.includes(s) ? s : 'unknown'

// A narrow interface for the flow. Neither credentials nor vehicle/session records leave here.
function createObserver({file,token,clock=Date.now,request=fetch}) {
  const started = clock()
  const data = file && fs.existsSync(file) ? JSON.parse(fs.readFileSync(file,'utf8')) :
    {events:[],segments:[],lastReading:null}
  let state = {}, last = null, current = null, lastApi = 0, busy = false, dirty = false
  let mode = 'unknown', space = 'UNKNOWN', gates = {}, disk = 'ok'
  const pending = []
  function change(id,value,at=clock()) {
    if (state[id]===value) return
    const prev = state[id] || null
    state[id]=value
    const event={id,value,prev,at}
    data.events.unshift(event)
    data.events.length=Math.min(500,data.events.length)
    pending.push(event)
    dirty=true
  }
  function mqtt(connected) {
    // The MQTT node reports "connecting" before the first successful handshake.
    if (!connected && !state.mqtt && clock()-started < 5000) return
    change('mqtt',connected?'online':'offline')
  }
  function check(now) {
    if (now-(last ?? started)>=TTL) {
      change('P1','STALE',(last ?? started)+TTL)
      current=null
    }
  }
  function sample(topic,p,retained) {
    const now=clock(), at=p?.observed_at_ms
    if (topic!==TOPIC || retained || p?.v!==1 || p.device_id!=='park-01' ||
        p.space_id!=='P1' || !Number.isSafeInteger(at) || at>now || now-at>=TTL ||
        at<=(data.lastReading || 0) || !['EMPTY','OCCUPIED','UNKNOWN'].includes(p.sensor_status)) return false
    check(at)
    const value=p.sensor_status
    if (current) current.end=at
    if (!current || current.value!==value) {
      current={at,end:at,value,filled:current?.value==='EMPTY' && value==='OCCUPIED'}
      data.segments.push(current)
    }
    last=data.lastReading=at
    change('P1',value,at)
    dirty=true
    return true
  }
  function unavailable() {
    change('api','offline')
    for(const id of ids) change(id,'unknown')
    space='UNKNOWN';gates={};mode='unknown'
  }
  async function poll() {
    if (busy) return
    busy=true
    try {
      const res=await request('http://127.0.0.1:8001/api/v1/dashboard/overview',{
        method:'GET',redirect:'error',signal:AbortSignal.timeout(2800),
        headers:{Authorization:'Bearer '+token}
      })
      if (!res.ok) throw Error()
      const d=await res.json()
      const p=d.spaces.find(x=>x.id==='P1')
      if (!p || !Array.isArray(d.devices) || !Array.isArray(d.gates)) throw Error()
      lastApi=clock()
      mode=valid(d.device_mode,['physical','simulated'])
      space=valid(p.logical_status,['AVAILABLE','OCCUPIED','BLOCKED','RESERVED'])
      change('api','online')
      for(const id of ids) change(id,valid(d.devices.find(x=>x.id===id)?.state,['online','offline','stale']))
      for(const id of ['entrance','exit']) gates[id]=state['gate-01']==='online' ?
        valid(d.gates.find(x=>x.id===id)?.controller_state,['OPEN','CLOSED']) : 'unknown'
    } catch {unavailable()} finally {busy=false}
  }
  function tick() {
    const now=clock()
    check(now)
    if(now-started>=5000 && !state.mqtt) mqtt(false)
    if(now-(lastApi||started)>8000) unavailable()
    if(current) {current.end=now;dirty=true}
    data.segments=data.segments.filter(s=>s.end>=now-HOUR)
    return pending.splice(0)
  }
  function save() {
    if(!file || !dirty) return
    try {
      fs.writeFileSync(file+'.tmp',JSON.stringify(data))
      fs.renameSync(file+'.tmp',file)
      dirty=false;disk='ok'
    } catch {disk='error'}
  }
  function snapshot() {
    const now=clock(), start=now-HOUR
    let known=0,occupied=0
    const bins=Array.from({length:60},()=>[0,0])
    for(const seg of data.segments) {
      if(seg.value==='UNKNOWN') continue
      for(let i=0;i<60;i++) {
        const left=start+i*60000
        const dt=Math.max(0,Math.min(left+60000,seg.end)-Math.max(seg.at,left))
        bins[i][0]+=dt;known+=dt
        if(seg.value==='OCCUPIED') {bins[i][1]+=dt;occupied+=dt}
      }
    }
    return {now,started,mode,space,gates,state,disk,lastReading:data.lastReading,
      known,occupied,percent:known?Math.round(100*occupied/known):null,
      entries:data.segments.filter(s=>s.at>=start && s.filled).length,
      bins:bins.map(([all,n])=>all?Math.round(100*n/all):null),events:data.events.slice(0,80)}
  }
  return {poll,tick,mqtt,sample,save,snapshot}
}
module.exports={createObserver,TOPIC}
