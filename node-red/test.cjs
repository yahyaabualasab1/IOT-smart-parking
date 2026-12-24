const {test}=require('node:test')
const assert=require('node:assert/strict')
const {createObserver,TOPIC}=require('./observer.cjs')
const fs=require('node:fs'),os=require('node:os'),path=require('node:path')
function harness(extra={}) {
  let now=10000000
  const o=createObserver({clock:()=>now,...extra})
  return {o,advance(ms){now+=ms;o.tick()},send(state,p={},retained=false){
    return o.sample(TOPIC,{v:1,device_id:'park-01',space_id:'P1',observed_at_ms:now,sensor_status:state,...p},retained)
  }}
}
test('no data, outage, recovery and occupancy duration exclude gaps',()=>{
 const {o,advance,send}=harness()
 advance(15000)
 assert.equal(o.snapshot().state.P1,'STALE')
 assert.equal(o.snapshot().percent,null)
 send('EMPTY');advance(5000);send('OCCUPIED');advance(10000)
 assert.equal(o.snapshot().entries,1)
 assert.equal(o.snapshot().percent,67)
 advance(5000);advance(60000)
 assert.equal(o.snapshot().state.P1,'STALE')
 assert.equal(o.snapshot().events.filter(e=>e.id==='P1'&&e.value==='STALE').length,2)
 const valid=o.snapshot().known
 advance(100000)
 assert.equal(o.snapshot().known,valid)
 send('EMPTY');advance(1000)
 assert.equal(o.snapshot().events[0].prev,'STALE')
 assert.equal(o.snapshot().bins.at(-1),0)
 advance(3601000)
 assert.equal(o.snapshot().percent,null)
})
test('reject retained, stale, duplicate and unrelated packets',()=>{
 const {send,o}=harness()
 assert.equal(send('EMPTY',{},true),false)
 for(const bad of [{v:2},{space_id:'P2'},{device_id:'gate-01'},{observed_at_ms:1},{observed_at_ms:10000001}])
   assert.equal(send('EMPTY',bad),false)
 assert.equal(send('OPEN'),false)
 assert.equal(send('EMPTY'),true)
 assert.equal(send('OCCUPIED'),false)
 assert.equal(o.snapshot().state.P1,'EMPTY')
})
test('dashboard uses only projected fields and marks API outages',async()=>{
 let bad=false
 const {o}=harness({token:'secret-fixture',request:async(url,opts)=>{
   assert.equal(opts.method,'GET')
   assert.equal(url,'http://127.0.0.1:8001/api/v1/dashboard/overview')
   return {ok:!bad,json:async()=>({devices:[{id:'gate-01',state:'online'}],gates:[{id:'exit',controller_state:'OPEN'}],spaces:[{id:'P1',logical_status:'RESERVED',session:{plate_number:'hidden-fixture'}}]})}
 }})
 await o.poll()
 assert.equal(o.snapshot().gates.exit,'OPEN')
 assert.doesNotMatch(JSON.stringify(o.snapshot()),/fixture/)
 bad=true;await o.poll()
 assert.equal(o.snapshot().state.api,'offline')
 assert.equal(o.snapshot().gates.exit,undefined)
})
test('history survives restart without reporting old readings as live',()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'nr-p1-'))
 const file=path.join(dir,'history.json')
 const {o,send,advance}=harness({file})
 send('OCCUPIED');advance(6000);o.save()
 const second=createObserver({file,clock:()=>10010000})
 assert.equal(second.snapshot().state.P1,undefined)
 assert.equal(second.snapshot().known,6000)
 fs.unlinkSync(file);fs.rmdirSync(dir)
})
test('only one MQTT subscription, no actuator or publisher nodes',()=>{
 const flow=require('./flows.json')
 assert.deepEqual(flow.filter(n=>n.type==='mqtt in').map(n=>n.topic),[TOPIC])
 assert.equal(flow.some(n=>/mqtt out|serial|exec/.test(n.type)),false)
 assert.equal(flow.find(n=>n.type==='http in').method,'get')
})
