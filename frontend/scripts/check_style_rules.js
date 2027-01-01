import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import stylelint from 'stylelint';

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), '..');
const FEWEST_FILES = 300;

const { results } = await stylelint.lint({
	cwd: FRONTEND,
	files: 'src/**/*.{svelte,css}',
	configFile: join(FRONTEND, 'stylelint.config.js')
});

const read = results.filter((one) => !one.ignored).length;
if (read < FEWEST_FILES) {
	console.error(`\nstyle rules: only ${read} files were read. That is too few to be right.\n`);
	process.exit(1);
}

const faults = results.flatMap((one) =>
	one.warnings.map(
		(fault) =>
			`  ${one.source?.replaceAll('\\', '/').split('/frontend/')[1]}:${fault.line}  ${fault.text}`
	)
);

if (faults.length > 0) {
	console.error(
		'\nA style here does not do what it says: a later line undoes it, or nothing reads it.\n'
	);
	console.error(`${faults.join('\n')}\n`);
	console.error('Write each selector once, and `font` before the parts of it that differ.\n');
	process.exit(1);
}

console.log(`style rules: ${read} files, every style does what it says`);
