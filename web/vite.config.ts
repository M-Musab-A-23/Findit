import {defineConfig} from "vite";

// Findit's pages may not load images from data addresses, so small images stay separate files.
export default defineConfig({build:{assetsInlineLimit:0}});
