import { api, isMissing } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { bridge, type PopoutHand } from '$lib/bridge';
import {
	canStepBack,
	canStepForward,
	playOn,
	runGoesOn,
	stepBack,
	stepForward
} from './asset-view';
import { heldOf, mini } from './mini.svelte';
import { passBy } from './not-given';

const POPOUT_CHANNEL = 'sift.popout-window';

export const ASK_MS = 3000;

export type Hand = PopoutHand;

export interface Around {
	back: boolean;
	forward: boolean;
	goesOn: boolean;
}

interface EndRule {
	pictures: boolean;
	wraps: boolean;
}

type Asked = 'forward' | 'back' | 'on' | 'around';

type Message =
	| { kind: 'where'; asset: string }
	| { kind: 'back'; asset: string; at: number; paused: boolean }
	| { kind: 'ask'; ask: number; what: Asked; from: string; rule: EndRule; gone?: string }
	| { kind: 'answer'; ask: number; to: string | null; around: Around };

const ASKS: readonly string[] = ['forward', 'back', 'on', 'around'];

function isMessage(data: unknown): data is Message {
	if (typeof data !== 'object' || data === null) return false;
	const m = data as Record<string, unknown>;
	if (m.kind === 'where') return typeof m.asset === 'string';
	if (m.kind === 'back')
		return typeof m.asset === 'string' && Number.isFinite(m.at) && typeof m.paused === 'boolean';
	if (m.kind === 'ask')
		return (
			typeof m.ask === 'number' &&
			typeof m.what === 'string' &&
			ASKS.includes(m.what) &&
			typeof m.from === 'string' &&
			typeof m.rule === 'object' &&
			m.rule !== null &&
			(m.gone === undefined || typeof m.gone === 'string')
		);
	if (m.kind === 'answer') return typeof m.ask === 'number' && typeof m.around === 'object';
	return false;
}

let shown: string | null = null;

export function offersWindow(): boolean {
	return bridge.canKeepOnTop();
}

export async function keepOnTop(hand: Hand): Promise<boolean> {
	const before = shown;
	shown = hand.asset;
	const opened = await bridge.openPopout(hand);
	if (!opened) {
		shown = before;
		return false;
	}
	mini.close();
	return true;
}

export function answerTheWindow(channel?: BroadcastChannel): () => void {
	if (channel === undefined && (!offersWindow() || typeof BroadcastChannel === 'undefined'))
		return () => undefined;
	const line = channel ?? new BroadcastChannel(POPOUT_CHANNEL);
	line.onmessage = (event: MessageEvent) => void heard(line, event.data);
	return () => line.close();
}

async function heard(line: BroadcastChannel, data: unknown): Promise<void> {
	if (!isMessage(data)) return;
	if (data.kind === 'where') shown = data.asset;
	else if (data.kind === 'back') {
		if (data.asset !== shown) return;
		shown = null;
		await takeBack(data.asset, data.at, data.paused);
	} else if (data.kind === 'ask') line.postMessage(await answer(data));
}

async function takeBack(asset: string, at: number, paused: boolean): Promise<void> {
	try {
		const file = await api.get<components['schemas']['AssetDetail']>(
			`/assets/${encodeURIComponent(asset)}`
		);
		const held = heldOf(file);
		mini.open(file.concealed ? held : { ...held, at: at > 0 ? at : undefined, paused }, {
			width: window.innerWidth,
			height: window.innerHeight
		});
	} catch {}
}

async function answer(asked: Extract<Message, { kind: 'ask' }>): Promise<Message> {
	const { what, from, rule, gone } = asked;
	if (gone !== undefined) passBy(gone);
	let to: string | null = from;
	if (what === 'forward') to = await stepForward(from);
	else if (what === 'back') to = stepBack(from);
	else if (what === 'on') to = await playOn(from, rule);
	const at = to ?? from;
	return { kind: 'answer', ask: asked.ask, to, around: aroundOf(at, rule) };
}

function aroundOf(id: string, rule: EndRule): Around {
	return {
		back: canStepBack(id),
		forward: canStepForward(id),
		goesOn: runGoesOn(id, { pictures: rule.pictures })
	};
}

export async function closeWhatTheVaultHidesInTheWindow(): Promise<void> {
	const held = shown;
	if (held === null) return;
	try {
		const file = await api.get<components['schemas']['AssetDetail']>(
			`/assets/${encodeURIComponent(held)}`
		);
		if (file.concealed) await bridge.closePopout();
	} catch (error) {
		if (isMissing(error)) await bridge.closePopout();
	}
}

export class PageLink {
	#line: BroadcastChannel;
	#waiting = new Map<number, (answer: { to: string | null; around: Around }) => void>();
	#next = 0;

	constructor(line: BroadcastChannel = new BroadcastChannel(POPOUT_CHANNEL)) {
		this.#line = line;
		line.onmessage = (event: MessageEvent) => {
			const data: unknown = event.data;
			if (!isMessage(data) || data.kind !== 'answer') return;
			this.#waiting.get(data.ask)?.({ to: data.to, around: data.around });
			this.#waiting.delete(data.ask);
		};
	}

	showing(asset: string): void {
		this.#line.postMessage({ kind: 'where', asset } satisfies Message);
	}

	handBack(asset: string, at: number, paused: boolean): void {
		this.#line.postMessage({ kind: 'back', asset, at, paused } satisfies Message);
	}

	ask(
		what: Asked,
		from: string,
		rule: EndRule,
		gone?: string
	): Promise<{ to: string | null; around: Around } | null> {
		const ask = (this.#next += 1);
		return new Promise((settle) => {
			const timer = setTimeout(() => {
				this.#waiting.delete(ask);
				settle(null);
			}, ASK_MS);
			this.#waiting.set(ask, (answer) => {
				clearTimeout(timer);
				settle(answer);
			});
			this.#line.postMessage({ kind: 'ask', ask, what, from, rule, gone } satisfies Message);
		});
	}

	close(): void {
		this.#line.close();
	}
}
