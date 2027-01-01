import { serverBootId } from '$lib/shell/health';

const SWITCH_LIMIT_MS = 90_000;

const SWITCH_POLL_MS = 500;

let generation = 0;

export function abandonSwitches(): void {
	generation += 1;
}

export async function followSwitch(
	before: string | null,
	{
		limitMs = SWITCH_LIMIT_MS,
		pollMs = SWITCH_POLL_MS,
		arrive = () => location.assign('/')
	}: { limitMs?: number; pollMs?: number; arrive?: () => void } = {}
): Promise<boolean> {
	const mine = generation;
	const deadline = Date.now() + limitMs;
	while (Date.now() < deadline) {
		await new Promise((settle) => setTimeout(settle, pollMs));
		if (mine !== generation) return false;
		const now = await serverBootId();
		if (mine !== generation) return false;
		if (now !== null && (before === null || now !== before)) {
			arrive();
			return true;
		}
	}
	return false;
}
