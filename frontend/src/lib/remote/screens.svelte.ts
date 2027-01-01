import { ApiError, api } from '$lib/api/client';
import { screenChanges } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import type { RemoteAction } from '$lib/shell/shortcuts';

import { labelFor, REPORT_EVERY_MS } from './offer.svelte';
import type { CommandSent, RemoteScreens, ScreenOut } from './wire';

const SCREENS = '/remote/screens';

type AssetDetail = components['schemas']['AssetDetail'];

const ANSWER_MS = 5_000;

const TICK_MS = 500;

const NO_ANSWER = "The screen didn't respond. It may be asleep or closed.";

function mintController(): string {
	const bytes = new Uint8Array(16);
	crypto.getRandomValues(bytes);
	return 'phone-' + Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export class RemoteList {
	screens = $state<ScreenOut[]>([]);
	read = $state(false);
	notOffering = $state(0);
	picked = $state<string | null>(null);
	names = $state<Record<string, string>>({});
	problem = $state<string | null>(null);
	at = $state(0);
	#listedFor = $state(30);
	#readAt = $state(0);
	#waiting: { id: string; screen: string; sentAt: number } | null = null;
	#unanswered: { screen: string; at: number } | null = null;
	#asked = new Set<string>();
	#watching = 0;
	#timer: ReturnType<typeof setInterval> | null = null;
	#tick: ReturnType<typeof setInterval> | null = null;
	readonly controller = mintController();
	#held: { screen: string; at: number } | null = null;
	readonly #now: () => number;
	readonly #label: () => string;

	constructor(
		now: () => number = () => performance.now(),
		label: () => string = () => labelFor(false, navigator.userAgent)
	) {
		this.#now = now;
		this.#label = label;
		this.at = now();
		screenChanges.subscribe(() => {
			if (this.#watching > 0) void this.load().catch(() => {});
		});
	}

	async load(): Promise<void> {
		let answer: RemoteScreens;
		try {
			answer = await api.get<RemoteScreens>(SCREENS);
		} catch (error) {
			this.problem = wordsFor(error);
			throw error;
		}
		this.screens = answer.screens;
		this.notOffering = answer.not_offering;
		this.#listedFor = answer.listed_for_seconds;
		this.#readAt = this.#now();
		this.at = this.#readAt;
		this.read = true;
		if (!answer.screens.some((one) => one.screen === this.picked)) {
			this.picked = answer.screens[0]?.screen ?? null;
		}
		this.#settleWaiting();
		this.#heardSince();
		this.learnNames();
		if (this.#watching > 0) this.#pace(answer.listed_for_seconds);
		this.#settleHold();
	}

	#settleHold(): void {
		const inFront = typeof document === 'undefined' || document.visibilityState !== 'hidden';
		const target = this.#watching > 0 && inFront ? (this.current?.screen ?? null) : null;
		const held = this.#held;
		const at = this.#now();
		if (held !== null && held.screen !== target) {
			this.#held = null;
			void this.#quietly(() => api.del(`${SCREENS}/${held.screen}/controllers/${this.controller}`));
		}
		if (target === null) return;
		if (this.#held !== null && at - this.#held.at < REPORT_EVERY_MS) return;
		this.#held = { screen: target, at };
		void this.#quietly(() =>
			api.put(`${SCREENS}/${target}/controllers/${this.controller}`, {
				body: { label: this.#label() }
			})
		);
	}

	async #quietly(request: () => Promise<unknown>): Promise<void> {
		try {
			await request();
		} catch {}
	}

	#pace(listedFor: number): void {
		if (this.#timer !== null) clearInterval(this.#timer);
		this.#timer = setInterval(() => void this.load().catch(() => {}), (listedFor * 1000) / 2);
	}

	tick(): void {
		this.at = this.#now();
		const waiting = this.#waiting;
		if (waiting !== null && this.at - waiting.sentAt >= ANSWER_MS) {
			this.#waiting = null;
			this.problem = NO_ANSWER;
			this.#unanswered = { screen: waiting.screen, at: this.at };
		}
	}

	#heardSince(): void {
		const unanswered = this.#unanswered;
		if (unanswered === null || this.problem !== NO_ANSWER) return;
		const screen = this.screens.find((one) => one.screen === unanswered.screen);
		if (screen === undefined) return;
		if (this.#readAt - screen.heard_seconds_ago * 1000 <= unanswered.at) return;
		this.#unanswered = null;
		this.problem = null;
	}

	#settleWaiting(): void {
		const waiting = this.#waiting;
		if (waiting === null) return;
		const screen = this.screens.find((one) => one.screen === waiting.screen);
		if (screen?.acted_on !== waiting.id) return;
		this.#waiting = null;
		if (this.problem === NO_ANSWER) this.problem = null;
	}

	watch(): () => void {
		this.#watching += 1;
		void this.load().catch(() => {});
		this.#tick ??= setInterval(() => this.tick(), TICK_MS);
		const back = () => {
			if (document.visibilityState === 'visible') void this.load().catch(() => {});
			else this.#settleHold();
		};
		document.addEventListener('visibilitychange', back);
		return () => {
			document.removeEventListener('visibilitychange', back);
			this.#watching -= 1;
			this.#settleHold();
			if (this.#watching > 0) return;
			if (this.#timer !== null) clearInterval(this.#timer);
			if (this.#tick !== null) clearInterval(this.#tick);
			this.#timer = null;
			this.#tick = null;
		};
	}

	learnNames(): void {
		for (const screen of this.screens) {
			const id = screen.file;
			if (id === null || this.#asked.has(id)) continue;
			this.#asked.add(id);
			void api
				.get<AssetDetail>(`/assets/${id}`)
				.then((file) => {
					if (file.filename) this.names = { ...this.names, [id]: file.filename };
				})
				.catch(() => this.#asked.delete(id));
		}
	}

	heardAgo(screen: ScreenOut): number {
		return screen.heard_seconds_ago + Math.max(0, (this.at - this.#readAt) / 1000);
	}

	get live(): ScreenOut[] {
		return this.screens.filter((screen) => this.heardAgo(screen) < this.#listedFor);
	}

	get current(): ScreenOut | null {
		const live = this.live;
		return live.find((one) => one.screen === this.picked) ?? live[0] ?? null;
	}

	pick(screen: string): void {
		this.picked = screen;
		this.#settleHold();
		if (this.problem === NO_ANSWER && this.#unanswered?.screen !== screen) {
			this.#unanswered = null;
			this.problem = null;
		}
	}

	positionOf(screen: ScreenOut): number {
		if (!screen.playing) return screen.position;
		const carried = screen.position + Math.max(0, (this.at - this.#readAt) / 1000);
		return screen.length === null ? carried : Math.min(carried, screen.length);
	}

	async send(
		screen: string,
		action: RemoteAction,
		value: number | null = null
	): Promise<string | null> {
		try {
			const sent = await api.post<CommandSent>(`${SCREENS}/${screen}/commands`, {
				body: { action, value }
			});
			this.problem = null;
			this.#waiting = { id: sent.id, screen, sentAt: this.#now() };
			return sent.id;
		} catch (error) {
			this.problem = wordsFor(error);
			if (error instanceof ApiError && error.status === 404) void this.load().catch(() => {});
			return null;
		}
	}
}

function wordsFor(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return error instanceof Error ? error.message : String(error);
}

export const remoteList = new RemoteList();
