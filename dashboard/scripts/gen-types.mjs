// E5: TS types are GENERATED from /schema — never hand-written.
// `make check-types` fails CI when this output is stale.
import { compileFromFile } from "json-schema-to-typescript";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const schemaDir = join(here, "..", "..", "schema");
const outDir = join(here, "..", "src", "types");
mkdirSync(outDir, { recursive: true });

const banner = "/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */\n";
for (const [file, out] of [
  ["manifest.schema.json", "manifest.ts"],
  ["run-record.schema.json", "run-record.ts"],
  ["workflow-definition.schema.json", "workflow-definition.ts"],
  ["resume-lineage.schema.json", "resume-lineage.ts"],
]) {
  const ts = await compileFromFile(join(schemaDir, file), {
    bannerComment: banner,
    additionalProperties: false,
  });
  writeFileSync(join(outDir, out), ts);
  console.log(`generated src/types/${out}`);
}
