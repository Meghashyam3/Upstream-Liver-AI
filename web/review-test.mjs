import {audit} from './audit.mjs';
import {chromium} from "playwright";
import assert from "node:assert/strict";
import path from "node:path";
import {fileURLToPath} from "node:url";
const root=fileURLToPath(new URL("./out/",import.meta.url))
const browser=await chromium.launch({channel:"chrome",headless:true,args:["--enable-unsafe-swiftshader"]});
try{
 const p=await browser.newPage({viewport:{width:1366,height:768}});
 p.setDefaultTimeout(6500);
 const errors=[];
 p.on("pageerror",e=>{errors.push(e.message);console.error(e.message)});
 await p.addInitScript(()=>{sessionStorage.token="synthetic";sessionStorage.doctor="Demo"});
 let choices, multiple=true;
 let requests=0;
 const rev={number:0,notes:"",status:"Draft",findings:[{id:1,point:[24,20,15],ml:1,decision:"Pending"},{id:2,point:[20,20,10],ml:0.02,long_mm:4,decision:"Pending"}]};
 await p.context().route("**/*",r=>{
  const url=new URL(r.request().url()).pathname;
  if(url.startsWith("/portal/"))return r.fulfill({path:path.join(root,url.slice(8)||"index.html")});
  if(url==="/patients")return r.fulfill({json:[{id:1}]});
  if(url==="/auth/session")return r.fulfill({json:{id:1,doctor_name:"Demo"}});
  if(url==="/workspace")return r.fulfill({json:{role:"Reviewer",scans:[{id:1,pid:1,status:"Draft"}],jobs:[]}});
  if(url==="/studies/1")return r.fulfill({json:multiple?[{...rev,number:2},rev]:[rev]});
  if(url.endsWith("/decisions")){choices=r.request().postDataJSON();return r.fulfill({json:{ok:true}})}
  if(url.endsWith("/ct"))return r.fulfill({headers:{"x-spacing":"1,1,1","x-dim":"48,48,32","x-unit":"mm"},body:Buffer.alloc(48*48*32*2)});
  if(url.endsWith("/layers")){
 const body=Buffer.alloc(48*48*32);
 for(const [x,y,z] of [[24,20,15],[23,21,15],[20,20,10]]) body[x+48*(y+48*z)]=3;
 return r.fulfill({body});
 }
  if(url.endsWith("/surfaces")){requests++;
    const b=Buffer.alloc(60);b.writeUInt32LE(1);b.writeUInt32LE(3,4);b.writeUInt32LE(3,8);
    b.writeFloatLE(20,24);b.writeFloatLE(20,44);b.writeUInt32LE(1,52);b.writeUInt32LE(2,56);return r.fulfill({body:b})
  }
  return r.fulfill({json:{}})
 });
 await p.goto("http://localhost:3000/portal/?page=overview&study=1&revision=0&exports=1");
 await p.locator('#saved-exports[open]').waitFor()
 assert.equal(await p.getByLabel("Revision",{exact:true}).inputValue(),"0")
 assert.match(await p.innerText("#saved-exports"),/SUB-000001.*Study #1.*Revision 0/)
 multiple=false
 await p.goto("http://localhost:3000/portal/");
 const button=name=>p.getByRole("button",{name,exact:true});
 await button("Open").click();
 await p.locator('canvas[aria-label="Axial CT"]').waitFor();
 await p.keyboard.press("2");
 await audit(p,"review");
 await p.getByText("W 150 / L 60").first().waitFor();
 await p.keyboard.press("]");
 await p.keyboard.press("a");
 await p.getByText("Decisions backed up").waitFor();
 assert.equal(choices[1],"Accepted");
 await p.keyboard.press("u");
 await p.waitForTimeout(200);
 assert.equal(choices[1],"Pending");
 await button("Ruler").click();
 const box=await p.locator('canvas[aria-label="Axial CT"]').boundingBox();
 await p.mouse.move(box.x+50,box.y+50);await p.mouse.down();await p.mouse.move(box.x+100,box.y+110);await p.mouse.up();
 await p.getByText("Undo measurement (1)").waitFor();
 for(const width of [1366,1920]){
 await p.setViewportSize({width,height:width===1366?768:1080});
 for(const action of ["Save draft","Finalize review"]){
 const bounds=await button(action).boundingBox()
 assert(bounds && bounds.y>=0 && bounds.y+bounds.height<=p.viewportSize().height && bounds.x>=0 && bounds.x+bounds.width<=width,action+" outside viewport")
 }
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&document.documentElement.scrollHeight<=innerHeight))
 }
 assert.equal(requests,0)
 await button("Display controls").click()
 assert(!await p.locator("#display-controls").isVisible())
 await p.keyboard.press("c")
 await p.locator("#display-controls").waitFor()
 await button("Viewer shortcuts").click()
 await button("Close shortcuts").click()
 await button("Fullscreen").click()
 await p.waitForFunction(()=>!!document.fullscreenElement)
 await button("Fullscreen").click()
 await button("Split").click()
 await button("Superior").click()
 await p.locator("#candidate-1 button").first().click()
 const axial=p.locator('canvas[aria-label="Axial CT"]')
 const bounds=await axial.boundingBox()
 await p.mouse.click(bounds.x+2,bounds.y+2)
 await p.mouse.click(bounds.x+bounds.width*24.5/48,bounds.y+bounds.height*26.5/48)
 await p.locator(".surface-status").getByText("C1",{exact:true}).waitFor({timeout:4000})
 await p.locator(".candidates > details > summary").click()
 await p.locator("#candidate-2 button").first().click()
 await p.locator(".surface-status").getByText("C2",{exact:true}).waitFor()
 await audit(p,"split")
 await button("Linked").click()
 await button("3D").click();await button("Superior").click();
 assert.equal(requests,1)
 await p.getByLabel("Axial clip").fill("65");
 await audit(p,"surface");
 await button("Split").click()
 await button("Brush").click()
 const b2=await axial.boundingBox()
 await p.mouse.click(b2.x+20,b2.y+20)
 await p.waitForFunction(()=>document.querySelector(".meshPane").hidden,{},{timeout:4000})
 assert(await button("3D").isDisabled() && await button("Split").isDisabled())
 rev.status="Finalized"
 multiple=true
 await p.goto("http://localhost:3000/portal/?page=worklist&study=1&revision=2")
 await button("Reopen review").click()
 await button("Save draft").waitFor()
 await button("3D").click()
 await button("Superior").click()
 await p.getByLabel("Revision",{exact:true}).selectOption("0")
 await p.waitForFunction(()=>location.search.includes("revision=0"))
 await button("Superior").click()
 assert.equal(requests,3)
 assert.equal(await button("Reopen review").count(),0)
 const mesh=p.locator(".meshPane canvas[data-engine]")
 await mesh.evaluate(el=>el.dispatchEvent(new Event("webglcontextlost")))
 await button("Return to slices").click()
 await axial.waitFor()
 assert.equal(await mesh.count(),0)
 await button("3D").click()
 await button("Retry").click()
 await button("Superior").click()
 for(let i=0;i<2;i++){
 await button("Studies").click()
 assert.equal(await mesh.count(),0)
 await button("Open").click()
 await axial.waitFor()
 await button("3D").click()
 await button("Superior").click()
 }
 assert.deepEqual(errors,[]);
 console.log("Review browser checks passed")
}finally{await browser.close()}

