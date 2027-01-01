import {defineConfig} from "@playwright/test";
import {existsSync} from "node:fs";

const candidates = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
];
const executablePath = candidates.find(existsSync);
if (!executablePath) throw new Error("Chrome or Edge must already be installed for the browser check.");

export default defineConfig({
  testDir:"./tests",
  outputDir:"../.findit/runs/P06/playwright",
  workers:1,
  retries:0,
  timeout:90000,
  use:{browserName:"chromium",headless:true,actionTimeout:8000,viewport:{width:1440,height:960},
    launchOptions:{executablePath,args:["--disable-background-networking","--disable-component-update","--disable-sync"]},
  },
});
