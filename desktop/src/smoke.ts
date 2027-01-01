export const SMOKE_MARKER = 'sift-shell-smoke-ok';

export function answerSmokeRun(
	argv: readonly string[],
	write: (line: string) => void,
	stop: (code: number) => void
): boolean {
	if (!argv.includes('--smoke')) return false;
	write(`${SMOKE_MARKER}\n`);
	stop(0);
	return true;
}
