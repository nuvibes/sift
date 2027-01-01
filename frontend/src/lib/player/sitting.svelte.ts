import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { FilledClock } from '$lib/player/inside';

type ViewReport = components['schemas']['ViewReport'];

type SittingScreen = NonNullable<ViewReport['screen']>;
export type OpenedFrom = NonNullable<ViewReport['opened_from']>;

export type SittingPlace = Pick<
	ViewReport,
	'opened_from' | 'opened_from_id' | 'searched' | 'loop' | 'kept_filter' | 'theater_session'
> & { screen: SittingScreen };

export function inTheCorner(from: SittingPlace | null | undefined): SittingPlace {
	if (!from) return { screen: 'corner' };
	return {
		screen: 'corner',
		opened_from: from.opened_from ?? null,
		opened_from_id: from.opened_from_id ?? null,
		searched: from.searched ?? null,
		loop: from.loop ?? null,
		kept_filter: from.kept_filter ?? null
	};
}

export function newSittingId(): string {
	const bytes = new Uint8Array(16);
	crypto.getRandomValues(bytes);
	return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export interface SittingBaton {
	asset: string;
	id: string;
	from: number;
	sent: number | null;
	place: SittingPlace;
	magnified: boolean;
	filled: number;
}

const live = new Set<Sitting>();

export function noteMagnified(assetId: string): void {
	for (const one of live) if (one.on === assetId) one.magnify();
}

export function handOffSitting(assetId: string, screen: SittingScreen): SittingBaton | null {
	for (const one of live) {
		if (one.on === assetId && one.screen === screen) return one.handOff();
	}
	return null;
}

export class Sitting {
	#on: string | null = null;
	#from = 0;
	#id = '';
	#sent: number | null = null;
	#place: SittingPlace | null = null;
	#magnified = false;
	readonly #filled = new FilledClock();

	get on(): string | null {
		return this.#on;
	}

	get screen(): SittingScreen | null {
		return this.#place?.screen ?? null;
	}

	start(assetId: string, place: SittingPlace): void {
		this.end();
		this.#on = assetId;
		this.#from = performance.now();
		this.#sent = 0;
		this.#id = newSittingId();
		this.#place = place;
		this.#magnified = false;
		this.#filled.start();
		live.add(this);
		const sitting = this.#id;
		void api
			.post(`/assets/${assetId}/view`, {
				body: {
					...place,
					watch_ms: 0,
					already_reported_ms: null,
					position_ms: 0,
					ended: false,
					sitting
				}
			})
			.catch(() => {
				if (this.#on === assetId) this.#sent = null;
			});
	}

	end(): void {
		if (this.#on === null) return;
		const was = this.#on;
		const spent = Math.max(0, Math.round(performance.now() - this.#from));
		const before = this.#sent;
		const sitting = this.#id;
		const place = this.#place;
		const magnified = this.#magnified;
		this.#filled.stop();
		const filled = this.#filled.read();
		this.#on = null;
		this.#sent = null;
		this.#id = '';
		this.#place = null;
		live.delete(this);
		void api
			.post(`/assets/${was}/view`, {
				body: {
					...place,
					watch_ms: spent,
					already_reported_ms: before,
					position_ms: 0,
					ended: false,
					sitting,
					fullscreen_ms: filled,
					magnified
				},
				keepalive: true
			})
			.catch(() => {});
	}

	handOff(): SittingBaton | null {
		if (this.#on === null || this.#place === null) return null;
		this.#filled.stop();
		const baton: SittingBaton = {
			asset: this.#on,
			id: this.#id,
			from: this.#from,
			sent: this.#sent,
			place: this.#place,
			magnified: this.#magnified,
			filled: this.#filled.read()
		};
		this.#on = null;
		this.#sent = null;
		this.#id = '';
		this.#place = null;
		live.delete(this);
		return baton;
	}

	resume(baton: SittingBaton): void {
		this.end();
		this.#on = baton.asset;
		this.#from = baton.from;
		this.#sent = baton.sent;
		this.#id = baton.id;
		this.#place = baton.place;
		this.#magnified = baton.magnified;
		this.#filled.start();
		this.#filled.carry(baton.filled);
		live.add(this);
	}

	magnify(): void {
		if (this.#on !== null) this.#magnified = true;
	}
}

export function newSitting(): Sitting {
	return new Sitting();
}
