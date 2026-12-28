// Writes two tables into `static/theme-boot.js`, each from the one file that holds it: the
// family-to-face names, and the canvas colour of each base (from `src/app.css`), which the browser's
// own bar is painted in before any stylesheet has loaded.
//
// The boot script runs before the module graph exists, so it cannot import the table the store
// reads (`src/lib/theme/carried-faces.json`). Without the table it would stamp an older copy's
// family name (`grotesk`) as it stands, no stylesheet rule matches it, and the first frame after an
// update would be painted in the default faces. A copy kept by hand is the other way to get it
// there, and the one that drifts; so the table is written into the script between two marker
// lines, here, by `npm run fonts` (which `dev`, `build` and `prepare` all run), and
// `src/lib/theme/theme-boot.test.ts` refuses a script whose table and the file disagree.
//
// Formatted with the repository's own prettier settings after writing, so a run that changes
// nothing in the table writes the file back byte for byte.

import { readFile, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as prettier from 'prettier';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const TABLE = join(root, 'src/lib/theme/carried-faces.json');
const BOOT = join(root, 'static/theme-boot.js');

const STYLES = join(root, 'src/app.css');

const FACES = {
	start: '// BEGIN carried faces: written by scripts/write_theme_boot.js. Edit the json.',
	end: '// END carried faces'
};
const GROUNDS = {
	start: '// BEGIN grounds: written by scripts/write_theme_boot.js. Edit app.css.',
	end: '// END grounds'
};

function withTable(source, { start, end }, name, value) {
	const from = source.indexOf(start);
	const to = source.indexOf(end);
	if (from < 0 || to < from) {
		console.error(`${BOOT} has no "${start}" ... "${end}" block to write the table into.`);
		process.exit(1);
	}
	return (
		source.slice(0, from) +
		`${start}\n\t\tvar ${name} = ${JSON.stringify(value)};\n\t\t` +
		source.slice(to)
	);
}

const table = JSON.parse(await readFile(TABLE, 'utf8'));
const styles = await readFile(STYLES, 'utf8');
const grounds = Object.fromEntries(
	[...styles.matchAll(/^\[data-base='([a-z]+)'\] \{[^}]*?--p-bg: (#[0-9a-f]{6});/gm)].map(
		([, base, colour]) => [base, colour]
	)
);
if (Object.keys(grounds).length === 0) {
	console.error(`${STYLES} names no base's --p-bg.`);
	process.exit(1);
}
const source = await readFile(BOOT, 'utf8');
const written = withTable(
	withTable(source, FACES, 'carried', { display: table.display, body: table.body }),
	GROUNDS,
	'grounds',
	grounds
);
const options = (await prettier.resolveConfig(BOOT)) ?? {};
const formatted = await prettier.format(written, { ...options, filepath: BOOT });
if (formatted !== source) await writeFile(BOOT, formatted);
