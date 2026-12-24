const fs=require('node:fs')
const path=require('node:path')
const {parseEnv}=require('node:util')
const {createObserver}=require('./observer.cjs')
const runtime=path.resolve(__dirname,'.runtime')
const backend=path.resolve(__dirname,'../backend')
const profile=parseEnv(fs.readFileSync(path.join(backend,'.env.mqtt'),'utf8'))
if(profile.PARKING_ENV!=='development'||!profile.PARKING_DEV_VIEWER_TOKEN) throw Error('Missing development viewer')
process.env.P1_READ_PASSWORD=fs.readFileSync(path.join(backend,'.mqtt-dev','observer.key'),'utf8').trim()
fs.mkdirSync(runtime,{recursive:true})
fs.copyFileSync(path.join(__dirname,'flows.json'),path.join(runtime,'flows.json'))
fs.writeFileSync(path.join(runtime,'flows_cred.json'),JSON.stringify({
  'a1b2c3d400000010':{user:'node-red-p1',password:'${P1_READ_PASSWORD}'}
}))
module.exports={
  uiHost:'127.0.0.1', uiPort:1880, userDir:runtime, flowFile:'flows.json',
  httpAdminRoot:'/red', httpNodeRoot:'/api', httpStatic:path.join(__dirname,'public'),
  adminAuth:{type:'credentials',users:[],default:{permissions:'read'}},
  functionGlobalContext:{p1:createObserver({file:path.join(runtime,'history.json'),token:profile.PARKING_DEV_VIEWER_TOKEN})},
  exportGlobalContextKeys:false, functionExternalModules:false,
  externalModules:{autoInstall:false,palette:{allowInstall:false},modules:{allowInstall:false}},
  logging:{console:{level:'info',metrics:false,audit:false}}
}
