import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import vm from 'node:vm'
const read=file=>readFileSync(new URL(file,import.meta.url),'utf8')
const {brush,invert,packed}=await import('data:text/javascript;base64,'+Buffer.from(read('app/edit.js')).toString('base64'))
const v={dim:[32,32,32],spacing:[1,1,2]}
const mask=new Uint8Array(32**3)
for(let axis=0;axis<3;axis++){
 const edits=[]
 for(let i=0;i<50;i++){
  const e=brush(v,mask,axis,[16,16,16],2,2,i%2===0,true)
  assert(e.delta.length>1)
  invert(mask,[e])
  edits.push(e)
 }
 assert.deepEqual(packed(edits),[])
 while(edits.length)invert(mask,[edits.pop()])
 assert(!mask.some(Boolean))
}
let result
const self={postMessage:r=>result=r}
vm.runInNewContext(read('public/edit-worker.js'),{self,Uint8Array,Float32Array})
const input=Uint8Array.from([1,1,1,1,0,1,1,1,1])
function run(op){self.onmessage({data:{op,input,w:3,h:3,sx:1,sy:1,ct:new Int16Array(9),lo:1,hi:2}})}
run('Fill holes')
assert(result.every(Boolean))
run('Threshold')
assert(!result.some(Boolean))
run('Smooth')
assert.equal(result.length,9)
console.log('Three planes, 50 edits, undo, packing, fill, threshold and smoothing passed')
