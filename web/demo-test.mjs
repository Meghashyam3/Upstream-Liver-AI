import {audit} from './audit.mjs';
import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({channel:"chrome"});
try {
 const page=await browser.newPage();
 const requests=[];
 page.on("request",r=>requests.push(r.url()));
 page.setDefaultTimeout(4000);
 await page.goto("http://localhost:3000/portal/demo/index.html");
 await page.context().setOffline(true);
 await audit(page,"demo");
 await page.getByText("Region 2",{exact:false}).first().click();
 assert.equal(await page.locator("#slice").inputValue(),"41");
 await page.locator("select").first().selectOption("Accepted");
 assert.equal(await page.locator("#count").innerText(),"1 of 2 reviewed");
 await page.locator("#reset").click();
 assert.equal(await page.locator("#count").innerText(),"0 of 2 reviewed");
 assert.equal(requests.length,1);
 console.log("Offline demo navigation, review, reset and no API requests passed");
}finally{await browser.close()}
