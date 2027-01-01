export const TOKEN_FILE = 'src/app.css';

const DIRECT = /env\(\s*safe-area-inset-/g;

const DECLARATION = /^\s*--safe-(top|right|bottom|left):\s*env\(safe-area-inset-\1,\s*0px\);\s*$/;

interface DirectInset {
	file: string;
	lines: number[];
}

export function directInsets(files: readonly { file: string; text: string }[]): DirectInset[] {
	const found: DirectInset[] = [];
	for (const { file, text } of files) {
		const lines: number[] = [];
		text.split('\n').forEach((line, at) => {
			if (!DIRECT.test(line)) return;
			DIRECT.lastIndex = 0;
			if (file.endsWith(TOKEN_FILE) && DECLARATION.test(line)) return;
			lines.push(at + 1);
		});
		DIRECT.lastIndex = 0;
		if (lines.length > 0) found.push({ file, lines });
	}
	return found;
}
