// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { imports } from '$lib/library/imports.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { siftElsewhere } from './sift-elsewhere.svelte';

type StepBackCause = NonNullable<components['schemas']['QueueGlance']['step_back_for']>;

type BusyWith = 'processor' | 'graphics' | 'memory';

type StepBackFacts = Partial<
	Pick<
		components['schemas']['QueueGlance'],
		| 'stepping_back'
		| 'turbo_mode'
		| 'running'
		| 'step_back_share'
		| 'step_back_for'
		| 'step_back_over'
	>
>;

export const DEFAULT_SHARE = 25;

const SHARE_WORDS: Record<number, string> = {
	10: 'a tenth',
	20: 'a fifth',
	25: 'a quarter',
	50: 'half',
	75: 'three quarters',
	100: 'all'
};

export function shareWords(percent: number): string {
	return SHARE_WORDS[percent] ?? `${percent}%`;
}

const BUSY_WORDS: Record<BusyWith, string> = {
	processor: 'the CPU',
	graphics: 'the GPU',
	memory: 'most of the memory'
};

function device(elsewhere: boolean): string {
	return elsewhere ? 'the device running Sift' : 'this device';
}

export function ecoWhy(
	cause: StepBackCause | null | undefined,
	over: readonly BusyWith[] | null | undefined = [],
	elsewhere = false
): string {
	if (cause === 'playing') return 'a video is playing';
	if (cause === 'using') return 'someone is using Sift';
	if (cause !== 'others') return elsewhere ? 'someone is using it' : "you're working";
	const named = (over ?? []).map((one) => BUSY_WORDS[one]).filter(Boolean);
	if (named.length === 0) return 'other apps are busy';
	const last = named.pop();
	return `other apps are using ${named.length > 0 ? `${named.join(', ')} and ` : ''}${last}`;
}

export function usingShare(
	percent: number | null | undefined,
	cause: StepBackCause | null | undefined = 'input',
	over: readonly BusyWith[] | null | undefined = [],
	elsewhere = false
): string {
	return `Sift's tasks are using ${shareWords(percent ?? DEFAULT_SHARE)} of ${device(elsewhere)} while ${ecoWhy(cause, over, elsewhere)}`;
}

type TurboModeState = 'less' | 'full' | null;

export const TURBO_MODE_COPY = {
	name: 'Turbo mode',
	ecoName: 'Eco mode',
	lessPress: 'Click to use turbo mode, which lets Sift use the whole computer',
	full: (running: number, why: string, of = device(false)) =>
		`Sift is running ${running.toLocaleString()} ${running === 1 ? 'task' : 'tasks'} and may use all of ${of}, even though ${why}`,
	fullPress: 'Click to use eco mode, which leaves resources for your other apps',
	useTurbo: 'Use turbo mode',
	stepBack: 'Use eco mode',
	failed: "Sift couldn't change how much of this device it uses"
} as const;

export function turboModeState(page: StepBackFacts | null, isAdmin: boolean): TurboModeState {
	if (!isAdmin || page === null) return null;
	if ((page.running ?? 0) === 0) return null;
	if (page.turbo_mode === true) return 'full';
	if (page.stepping_back === true) return 'less';
	return null;
}

type Pressed = Pick<StepBackFacts, 'stepping_back' | 'turbo_mode'>;
let pressedFor: Pressed | null = null;

function withPress<T extends StepBackFacts>(page: T | null): T | null {
	return page === null || pressedFor === null ? page : { ...page, ...pressedFor };
}

export function currentTurboMode(isAdmin: boolean): TurboModeState {
	return turboModeState(withPress(imports.queue), isAdmin);
}

export function currentShare(): number {
	return imports.queue?.step_back_share ?? DEFAULT_SHARE;
}

function currentCause(): StepBackCause | null {
	return imports.queue?.step_back_for ?? null;
}

function currentOver(): BusyWith[] {
	return imports.queue?.step_back_over ?? [];
}

export function leafDimmed(
	state: TurboModeState,
	cause: StepBackCause | null = currentCause()
): boolean {
	return state === 'less' && cause === 'others';
}

export function turboModeSays(
	state: Exclude<TurboModeState, null>,
	share: number,
	cause: StepBackCause | null = currentCause(),
	over: readonly BusyWith[] = currentOver(),
	elsewhere: boolean = siftElsewhere.yes
): string {
	const running = imports.queue?.running ?? 0;
	return state === 'less'
		? usingShare(share, cause, over, elsewhere)
		: TURBO_MODE_COPY.full(running, ecoWhy(cause, over, elsewhere), device(elsewhere));
}

export function turboModeTip(
	state: Exclude<TurboModeState, null>,
	share: number = currentShare(),
	cause: StepBackCause | null = currentCause(),
	over: readonly BusyWith[] = currentOver(),
	elsewhere: boolean = siftElsewhere.yes
): string {
	const press = state === 'less' ? TURBO_MODE_COPY.lessPress : TURBO_MODE_COPY.fullPress;
	return `${turboModeSays(state, share, cause, over, elsewhere)}. ${press}.`;
}

export function turboModeHeading(state: Exclude<TurboModeState, null>): string {
	return state === 'less' ? TURBO_MODE_COPY.ecoName : TURBO_MODE_COPY.name;
}

const PRESS = '/jobs/turbo-mode';

function holdPress(pressed: Pressed | null): void {
	pressedFor = pressed;
	if (pressed !== null && imports.queue !== null) imports.queue = { ...imports.queue, ...pressed };
}

export async function pressTurboMode(on: boolean): Promise<void> {
	const page = imports.queue;
	const before: Pressed | null =
		page === null ? null : { stepping_back: page.stepping_back, turbo_mode: page.turbo_mode };
	const inPlay = page?.stepping_back === true || page?.turbo_mode === true;
	holdPress({ stepping_back: !on && inPlay, turbo_mode: on && inPlay });
	let answer: components['schemas']['StepBack'];
	try {
		answer = await api.post<components['schemas']['StepBack']>(PRESS, { body: { on } });
	} catch (error) {
		holdPress(null);
		if (before !== null && imports.queue !== null) imports.queue = { ...imports.queue, ...before };
		toasts.show(error instanceof ApiError ? TURBO_MODE_COPY.failed : UNREACHABLE, {
			tone: 'error',
			failure: error
		});
		return;
	}
	const answered: Pressed = { stepping_back: answer.stepping_back, turbo_mode: answer.turbo_mode };
	holdPress(answered);
	void imports.look().finally(() => {
		if (pressedFor === answered) pressedFor = null;
	});
}
