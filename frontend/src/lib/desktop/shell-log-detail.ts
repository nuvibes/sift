import { bridge } from '$lib/bridge';
import { fetchSettingValues, onSettingsSaved } from '$lib/settings-ui/settings';

const DETAIL = 'logs.detail';
const HIDE = 'logs.hide_personal';

let detail: unknown;
let hide: unknown;
let told: string | undefined;

export function tellShell(nextDetail: unknown, nextHide: unknown): void {
	if (nextDetail !== undefined) detail = nextDetail;
	if (nextHide !== undefined) hide = nextHide;
	if (detail === undefined) return;
	const detailed = detail === 'detailed';
	const hidden = hide === true;
	const pair = `${detailed}/${hidden}`;
	if (pair === told) return;
	told = pair;
	void bridge.shellLogDetail(detailed, hidden);
}

export async function tellShellLogDetail(): Promise<void> {
	try {
		const values = await fetchSettingValues();
		tellShell(values.get(DETAIL), values.get(HIDE));
	} catch {}
}

onSettingsSaved((saved) => {
	if (DETAIL in saved || HIDE in saved) tellShell(saved[DETAIL], saved[HIDE]);
});

export function forgetToldShellLogDetail(): void {
	told = undefined;
	detail = undefined;
	hide = undefined;
}
