import axe from 'axe-core'
import assert from 'node:assert/strict'
export async function audit(page,name){
 await page.evaluate(axe.source)
 const issues=await page.evaluate(async()=>{
  const result=await window.axe.run(document)
  return result.violations.filter(v=>['serious','critical'].includes(v.impact)||v.id==='color-contrast')
   .map(v=>[v.id,v.nodes.slice(0,4).map(n=>n.target.join(' '))])
 })
 if(issues.length){
  console.error(name,JSON.stringify(issues))
  process.exitCode=1
 }
 const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)
 assert(overflow<=1,name+' overflows by '+overflow)
 if(process.env.SNAPSHOTS)await page.screenshot({path:'snapshots/'+name+'.png',animations:'disabled'})
}
