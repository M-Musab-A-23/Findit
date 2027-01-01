import {test,expect} from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {spawn} from "node:child_process";
import type {ChildProcess} from "node:child_process";
import {resolve} from "node:path";

const root=resolve(process.cwd(),"..");
const origin="http://127.0.0.1:8765";
let child:ChildProcess|undefined;
let ticket:string;

test.beforeAll(async()=>{
  if((await fetch(origin+"/api/v1/health/live").catch(()=>null))!==null) {
    throw new Error("Port 8765 is already in use. Browser checks require an isolated service.");
  }
  child=spawn(resolve(root,process.platform==="win32"?".venv/Scripts/python.exe":".venv/bin/python"),["-B","-m","scripts.browser_fixture"],{cwd:root,windowsHide:true});
  ticket=await new Promise<string>((resolveTicket,reject)=>{
    let output="";
    const timeout=setTimeout(()=>reject(new Error("Test service did not issue a launch ticket")),12000);
    child?.stdout?.on("data",chunk=>{
      output+=String(chunk);
      const found=output.match(/TICKET ([A-Za-z0-9_-]{43})/);
      if(found){clearTimeout(timeout);resolveTicket(found[1]);}
    });
    child?.on("error",error=>{clearTimeout(timeout);reject(error)});
    child?.on("exit",()=>{clearTimeout(timeout);reject(new Error("Test service exited"))});
  });
  for(let tries=0;tries<60;tries++){
    if((await fetch(origin+"/api/v1/health/live").catch(()=>null))?.ok)return;
    await new Promise(resolveDelay=>setTimeout(resolveDelay,100));
  }
  throw new Error("Test service not ready.");
});

test.afterAll(()=>child?.kill());

test("laptop names, drawers, private documents and both themes",async({page},info)=>{
  const external=new Set<string>();
  page.on("request",request=>{if(!request.url().startsWith(origin+"/"))external.add(request.url())});
  const nav=page.getByRole("navigation",{name:"Main"});
  const fits=async(width:number)=>expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  const accessible=async()=>{
    await page.waitForTimeout(700);
    const axe=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21aa"]).analyze();
    expect(axe.violations.map(item=>item.id)).toEqual([]);
  };
  await page.goto(origin+"/#ticket="+ticket);
  await page.getByRole("button",{name:"Look through this laptop"}).click();
  await expect(page.getByText("5 files in 2 drawers")).toBeVisible();
  const query=page.getByLabel("What do you remember about it?");
  await expect(query).toBeFocused();
  await query.fill("report");
  await expect(page.locator(".card3d--up em").first()).toHaveText("Click to open");
  await expect(page.getByText("2 files match")).toBeVisible();
  await page.screenshot({path:info.outputPath("home-dark.png")});
  await query.press("Enter");
  await expect(page.getByRole("heading",{name:"2 files for"})).toBeVisible();
  expect(page.url()).toBe(origin+"/search");
  await expect(page.getByRole("button",{name:/^Open .*report/})).toHaveCount(2);
  await accessible();
  await page.reload();
  await expect(page.getByRole("heading",{name:"2 files for"})).toBeVisible();

  const top=await page.locator(".top .button").boundingBox();
  await page.getByLabel("Search",{exact:true}).fill("greenhouse");
  await page.getByLabel("Search",{exact:true}).press("Enter");
  await expect(page.locator(".hit-title")).toHaveText(["notes.txt"]);
  await expect(page.locator(".hit")).toContainText("and 1 more copy");
  await expect(page.locator(".hit mark").first()).toHaveText("greenhouse");
  await nav.getByRole("link",{name:"Search"}).click();
  await page.waitForTimeout(1300);
  const roof=await page.evaluate(()=>Math.min(...[...document.querySelectorAll(".stage .face")].map(item=>item.getBoundingClientRect().top)));
  expect(roof).toBeGreaterThan(top!.y+top!.height);

  await nav.getByRole("link",{name:"Drawers"}).click();
  await expect(page.getByRole("heading",{name:"Drawers"})).toBeVisible();
  await page.getByLabel("Open drawer").selectOption({label:"Downloads"});
  await expect(page.getByRole("button",{name:"Open climate-report.pdf"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Open setup.exe"})).toHaveCount(0);
  await page.waitForTimeout(1100);
  await page.locator(".card3d",{hasText:"climate-report.pdf"}).dispatchEvent("mouseover");
  await expect(page.locator(".row--on")).toContainText("climate-report.pdf");
  await page.locator(".drawer--open .drawer-front").dispatchEvent("click");
  await expect(page.getByRole("heading",{name:"Downloads"})).toBeVisible();
  await page.waitForTimeout(1100);
  await page.locator(".card3d",{hasText:"final2.txt"}).dispatchEvent("click");
  await expect(page.getByText("Opening final2.txt")).toBeVisible();
  await accessible();

  await nav.getByRole("link",{name:"Documents"}).click();
  await page.getByRole("button",{name:"New collection"}).click();
  await page.getByLabel("Collection name").fill("Field notes");
  await page.getByRole("button",{name:"Create collection"}).click();
  await expect(page.getByRole("heading",{name:"Add files to Field notes"})).toBeVisible();
  await page.locator("input[type=file]").setInputFiles({
    name:"canopy.txt",mimeType:"text/plain",buffer:Buffer.from("Open plots averaged 26°C and shaded plots 24°C at noon."),
  });
  await page.getByRole("checkbox",{name:"I confirm"}).check();
  await page.getByRole("button",{name:"Add files",exact:true}).click();
  await expect(page.getByRole("heading",{name:"1 file added"})).toBeVisible({timeout:20000});

  await nav.getByRole("link",{name:"Search"}).click();
  await query.fill("plots shaded");
  await query.press("Enter");
  await page.getByText("Added documents").click();
  await expect(page.getByRole("heading",{name:"1 document mentions"})).toBeVisible();
  await expect(page.getByText("From line 1")).toBeVisible();
  await page.getByRole("button",{name:"Collect passages"}).click();
  await expect(page.getByRole("heading",{name:"Passages from your documents"})).toBeVisible();
  await page.getByRole("button",{name:"canopy.txt, line 1",exact:true}).click();
  await expect(page.getByRole("button",{name:"Copy passage"})).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading",{name:"Passages from your documents"})).toBeVisible();
  await page.getByLabel("File type").selectOption("pdf");
  await expect(page.getByRole("heading",{name:"Nothing in Field notes mentions"})).toBeVisible();
  await page.route("**/api/v1/search",route=>route.abort(),{times:1});
  await page.getByRole("button",{name:"Clear filters"}).click();
  await expect(page.getByRole("alert")).toContainText("interrupted");
  await expect(page.locator(".hit")).toHaveCount(0);
  await page.getByRole("button",{name:"Try again"}).click();
  await expect(page.locator(".hit")).toHaveCount(1);
  await accessible();

  await page.getByRole("button",{name:"Light mode"}).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme","light");
  await nav.getByRole("link",{name:"Settings"}).click();
  await expect(page.getByRole("heading",{name:"Settings"})).toBeVisible();
  await expect(page.getByText("can be searched by what is inside")).toBeVisible();
  await accessible();
  await page.goto(origin+"/evaluation");
  await expect(page.getByRole("heading",{name:"Search quality"})).toBeVisible();
  for(const width of [768,390,320])for(const path of ["/","/drawers","/collections","/settings","/help"]){
    await page.setViewportSize({width,height:844});
    await page.goto(origin+path);
    await expect(page.locator("h1")).toBeVisible();
    await page.waitForTimeout(700);
    await fits(width);
  }
  await page.setViewportSize({width:1280,height:800});
  await page.getByRole("contentinfo").getByRole("link",{name:"Muhammad Musab Abdullah"}).click();
  await expect(page.getByRole("heading",{name:"Hi, I'm Musab"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Your files stay with you"})).toBeVisible();
  await expect(page.getByRole("contentinfo").getByRole("link",{name:"Source code"})).toHaveAttribute("href","https://github.com/M-Musab-A-23/Findit");
  await accessible();

  await nav.getByRole("link",{name:"Drawers"}).click();
  await page.getByRole("link",{name:"How to use Findit"}).click();
  await page.waitForTimeout(700);
  await page.getByRole("link",{name:"Close Findit"}).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading",{name:"Close Findit"})).toBeInViewport();
  await accessible();

  await nav.getByRole("link",{name:"Documents"}).click();
  await page.getByRole("button",{name:"Rebuild search list"}).click();
  const dialog=page.getByRole("dialog");
  await expect(dialog.getByRole("button",{name:"Cancel"})).toBeFocused();
  await dialog.getByRole("button",{name:"Rebuild list"}).click();
  await expect(page.getByText("The search list was rebuilt.")).toBeVisible();
  await page.getByRole("button",{name:"Delete canopy.txt"}).click();
  await expect(dialog).toContainText("Your original file stays where it is.");
  await dialog.getByRole("button",{name:"Delete document"}).click();
  await expect(page.getByText("canopy.txt was deleted from Findit.")).toBeVisible();
  await page.getByRole("button",{name:"Delete collection"}).click();
  await dialog.getByRole("button",{name:"Delete collection"}).click();
  await expect(page.getByText("Field notes was deleted from Findit.")).toBeVisible();
  await page.goto(origin+"/nowhere");
  await expect(page.getByRole("heading",{name:"This page doesn't exist"})).toBeVisible();
  expect([...external]).toEqual([]);
});
