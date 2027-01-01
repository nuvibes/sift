import { api, API_PREFIX, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import {
	arrivals,
	asTheFeed,
	assetState,
	downloadChanges,
	jobChanges,
	jobEnds,
	libraryChanges,
	messageChanges,
	mine,
	sameMusicChanges,
	screenChanges,
	settingChanges
} from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';
import { screenOffer } from '$lib/remote/offer.svelte';

type LiveState = components['schemas']['LiveState'];

const RECONNECT_MS = 2000;

const FULL_AGAIN_MS = 30_000;

const TOO_MANY = 429;

const POLICY_VIOLATION = 1008;

const TRY_AGAIN_LATER = 1013;

const BLIND_POLL_MS = 30_000;

type NextStep = 'come-back' | 'ask-whether';

export type Standing = 'opening' | 'live' | 'reconnecting' | 'full' | 'stopped';

export function liveWords(standing: Standing): string {
	if (standing === 'full')
		return 'Live updates are paused because you have too many Sift windows open';
	if (standing === 'reconnecting') return 'Reconnecting\u2026';
	if (standing === 'stopped') return 'Live updates stopped. Reload the page to see changes';
	return '';
}

// quirk: A browser reports a refused WebSocket handshake and a dropped network alike, as 1006
export function nextStep(code: number, opened: boolean): NextStep {
	if (code === POLICY_VIOLATION) return 'ask-whether';
	if (code === TRY_AGAIN_LATER) return 'come-back';
	if (opened) return 'come-back';
	return 'ask-whether';
}

function isFull(error: unknown): boolean {
	return error instanceof ApiError && error.status === TOO_MANY;
}

function streamUrl(since: string | null): string {
	const url = new URL(API_PREFIX + '/live/stream', window.location.href);
	url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
	if (since !== null) url.searchParams.set('since', since);
	return url.toString();
}

const HANDLED: Record<LiveState['about'][number], (state: LiveState) => void> = {
	library: () => libraryChanges.changed(),
	taken: () => libraryChanges.taken(),
	arrivals: () => arrivals.changed(),
	jobs: () => jobChanges.changed(),
	ended: () => jobEnds.changed(),
	downloads: () => downloadChanges.changed(),
	settings: () => settingChanges.changed(),
	mine: () => mine.changed(),
	screens: () => screenChanges.changed(),
	same_music: () => sameMusicChanges.changed(),
	messages: () => messageChanges.changed(),

	opinions: (state) => {
		for (const opinion of state.opinions ?? []) assetState.changed(opinion);
		if (state.more_opinions) arrivals.changed();
	},

	remote: (state) => screenOffer.receive(state.commands ?? [])
};

export class LiveFeed {
	live = $state(false);

	standing = $state<Standing>('opening');

	#socket: WebSocket | null = null;
	#reconnect: ReturnType<typeof setTimeout> | null = null;
	#blind: ReturnType<typeof setInterval> | null = null;
	#running = false;

	#marker: string | null = null;

	start(): void {
		if (this.#running) return;
		this.#running = true;
		this.#blind = setInterval(() => {
			if (!this.live) this.#readAgain();
		}, BLIND_POLL_MS);
		void this.#begin();
	}

	stop(): void {
		this.#running = false;
		this.#marker = null;
		this.standing = 'opening';
		if (this.#blind !== null) {
			clearInterval(this.#blind);
			this.#blind = null;
		}
		this.#teardown();
	}

	#readAgain(): void {
		asTheFeed(() => {
			libraryChanges.changed();
			arrivals.changed();
			jobChanges.changed();
			downloadChanges.changed();
			settingChanges.changed();
			mine.changed();
			screenChanges.changed();
			messageChanges.changed();
		});
	}

	async #begin(): Promise<void> {
		try {
			this.#marker = (await api.get<LiveState>('/live')).marker;
		} catch (error) {
			if (isFull(error)) {
				this.standing = 'full';
				this.#later(FULL_AGAIN_MS);
				return;
			}
			this.#marker = null;
		}
		this.#connect();
	}

	#connect(): void {
		this.#teardown();
		if (!this.#running) return;

		const socket = new WebSocket(streamUrl(this.#marker));
		this.#socket = socket;

		let opened = false;

		socket.onopen = () => {
			opened = true;
			this.live = true;
			this.standing = 'live';
		};

		socket.onmessage = (event: MessageEvent) => {
			this.apply(JSON.parse(String(event.data)) as LiveState);
		};

		socket.onclose = (event: CloseEvent) => {
			this.live = false;
			this.#socket = null;
			if (this.#running) this.#closed(event.code, opened);
		};
	}

	apply(state: LiveState): void {
		this.#marker = state.marker;
		if (state.queue) imports.told(state.queue);

		asTheFeed(() => {
			for (const about of state.about ?? []) {
				if (Object.hasOwn(HANDLED, about)) HANDLED[about](state);
			}
		});
	}

	get marker(): string | null {
		return this.#marker;
	}

	#closed(code: number, opened: boolean): void {
		const step = nextStep(code, opened);
		if (step === 'come-back') {
			this.standing = 'reconnecting';
			this.#later();
			return;
		}
		this.standing = 'reconnecting';
		void this.#askWhether();
	}

	async #askWhether(): Promise<void> {
		try {
			await api.get<LiveState>('/live');
		} catch (error) {
			if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
				this.standing = 'stopped';
				return;
			}
			if (isFull(error)) {
				this.standing = 'full';
				this.#later(FULL_AGAIN_MS);
				return;
			}
		}
		this.#later();
	}

	#later(wait = RECONNECT_MS): void {
		if (!this.#running) return;
		this.#reconnect = setTimeout(() => this.#connect(), wait);
	}

	#teardown(): void {
		this.live = false;
		if (this.#reconnect !== null) {
			clearTimeout(this.#reconnect);
			this.#reconnect = null;
		}
		if (this.#socket !== null) {
			// quirk: A WebSocket fires onclose for a close() its own page made as well
			this.#socket.onclose = null;
			this.#socket.onmessage = null;
			this.#socket.close();
			this.#socket = null;
		}
	}
}

export const live = new LiveFeed();
