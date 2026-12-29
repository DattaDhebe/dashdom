import { readFile } from "node:fs/promises";
import { transformAsync } from "@babel/core";
import linker from "@angular/compiler-cli/linker/babel";
import { build } from "esbuild";

// ngc compiles the application. Link the partially compiled Angular
// libraries at build time so the browser doesn't need the JIT compiler.
await build({
  entryPoints: ["angular/build/main.js"],
  outdir: "angular/output",
  entryNames: "app",
  splitting: true,
  bundle: true,
  minify: true,
  format: "esm",
  define: { ngDevMode: "false", ngJitMode: "false" },
  plugins: [{
    name: "angular-linker",
    setup(builder) {
      builder.onLoad({ filter: /@angular[\\/].*\.mjs$/ }, async ({ path }) => {
        const source = await readFile(path, "utf8");
        if (!source.includes("ɵɵngDeclare")) return;
        const result = await transformAsync(source, {
          filename: path, configFile: false, babelrc: false, plugins: [linker],
        });
        return { contents: result.code, loader: "js" };
      });
    },
  }],
});
