import type { components } from '$lib/api/schema';
import { api } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { screenChanges } from '$lib/library/changes.svelte';
import { readStored, writeStored } from '$lib/shell/remembered.svelte';
import {
	commanded,
	offerable,
	type Actions,
	type PlayerAction,
	type RemoteAction,
	type TheaterAction
} from '$lib/shell/shortcuts';

import type { RemoteCommand, RemoteScreens, ScreenReport } from './wire';

export const REPORT_EVERY_MS = 10_000;

const LOOK_EVERY_MS = 1_000;

const DRIFT_SECONDS = 2;

const THIS_BROWSER_KEY = 'sift.remote.this_browser';

export type ScreenState = Pick<
	components['schemas']['ScreenOut'],
	'playing' | 'position' | 'length' | 'file' | 'volume' | 'muted'
> &
	Partial<Pick<components['schemas']['ScreenOut'], 'cells' | 'focused'>> &
	Partial<Extras>;

type Extras = Pick<
	ScreenReport,
	| 'repeat'
	| 'shuffle'
	| 'loop_marks'
	| 'qualities'
	| 'quality'
	| 'favorite'
	| 'count'
	| 'timer'
	| 'every_cell'
	| 'cell_held'
	| 'cell_muted'
	| 'layouts'
	| 'layout'
	| 'presets'
	| 'cell_files'
>;

const MOST_CHOICES = 32;
const LONGEST_CHOICE = 80;

function choices(list: readonly string[] | undefined): string[] {
	return (list ?? [])
		.slice(0, MOST_CHOICES)
		.map((one) => one.slice(0, LONGEST_CHOICE))
		.filter((one) => one.length > 0);
}

function place(at: number | null | undefined, among: readonly string[]): number | null {
	return at === null || at === undefined || at < 0 || at >= among.length ? null : at;
}

export type Surface =
	| { kind: 'player'; actions: Actions<PlayerAction>; state: () => ScreenState }
	| { kind: 'theater'; actions: Actions<TheaterAction>; state: () => ScreenState };

export interface Offerable {
	actions: Actions<PlayerAction>;
	state: () => ScreenState;
}

export function offerViewer(
	showing: () => Offerable | null,
	own: () => Actions<PlayerAction> = () => ({}),
	ownState: () => Partial<ScreenState> = () => ({})
): () => void {
	return screenOffer.offer({
		kind: 'player',
		get actions(): Actions<PlayerAction> {
			return { ...(showing()?.actions ?? {}), ...own() };
		},
		state: () => ({
			...(showing()?.state() ?? {
				playing: false,
				position: 0,
				length: null,
				file: null,
				volume: 100,
				muted: false
			}),
			...ownState()
		})
	});
}

function mintScreen(): string {
	const bytes = new Uint8Array(16);
	crypto.getRandomValues(bytes);
	return 'screen-' + Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

function inTheApp(): boolean {
	return bridge.isDesktop();
}

export function labelFor(app: boolean, agent: string, machine: string | null = null): string {
	// quirk: An iPhone's user agent says it is like Mac OS X
	const system = /Windows/.test(agent)
		? 'Windows'
		: /iPhone|iPad/.test(agent)
			? 'an iPhone or iPad'
			: /Macintosh|Mac OS X/.test(agent)
				? 'macOS'
				: /Android/.test(agent)
					? 'Android'
					: /Linux/.test(agent)
						? 'Linux'
						: null;
	const what = app
		? 'The Sift app'
		: /Edg\//.test(agent)
			? 'Edge'
			: /Firefox\//.test(agent)
				? 'Firefox'
				: /Chrome\//.test(agent)
					? 'Chrome'
					: /Safari\//.test(agent)
						? 'Safari'
						: 'A browser';
	const where = app && machine ? machine : system;
	return where === null ? what : `${what} on ${where}`;
}

export function controlledWords(by: readonly string[]): string {
	if (by.length === 0) return '';
	const names = by.length === 1 ? by[0] : `${by.slice(0, -1).join(', ')} and ${by.at(-1)}`;
	return `Remote controlled from ${names}`;
}

function seconds(value: number | null): number | null {
	return value === null || !Number.isFinite(value) || value < 0 ? null : value;
}

export class ScreenOffer {
	readonly screen = mintScreen();

	thisBrowser = $state(readStored(THIS_BROWSER_KEY) === 'on');

	controlledBy = $state<string[]>([]);
	controlledSurface = $state<Surface['kind'] | null>(null);

	#surfaces: Surface[] = [];
	#timer: ReturnType<typeof setInterval> | null = null;
	#quietTimer: ReturnType<typeof setInterval> | null = null;
	#saidQuiet = false;
	#said: { report: string; position: number; playing: boolean; at: number } | null = null;
	#actedOn: string | null = null;
	#machine: string | null = null;
	#askedMachine = false;
	readonly #app: () => boolean;
	readonly #now: () => number;
	readonly #agent: () => string;
	readonly #machineName: () => Promise<string | null>;

	constructor(
		app: () => boolean = inTheApp,
		now: () => number = () => performance.now(),
		agent: () => string = () => navigator.userAgent,
		machineName: () => Promise<string | null> = () => bridge.machineName()
	) {
		this.#app = app;
		this.#now = now;
		this.#agent = agent;
		this.#machineName = machineName;
		screenChanges.subscribe(() => {
			if (this.#current() !== null) void this.#readControllers();
		});
	}

	async #readControllers(): Promise<void> {
		let answer: RemoteScreens | undefined;
		try {
			answer = await api.get<RemoteScreens>('/remote/screens');
		} catch {
			return;
		}
		const mine = answer?.screens.find((one) => one.screen === this.screen);
		const surface = this.#current();
		this.controlledBy = surface === null ? [] : (mine?.controlled_by ?? []);
		this.controlledSurface = surface?.kind ?? null;
	}

	get wallControlled(): boolean {
		return this.controlledSurface === 'theater' && this.controlledBy.length > 0;
	}

	get offered(): boolean {
		return this.#app() || this.thisBrowser;
	}

	get holdingBack(): boolean {
		return !this.offered && this.#surfaces.length > 0;
	}

	setThisBrowser(on: boolean): void {
		this.thisBrowser = on;
		writeStored(THIS_BROWSER_KEY, on ? 'on' : 'off');
		this.#settle();
	}

	offer(surface: Surface): () => void {
		this.#surfaces.push(surface);
		this.#settle();
		return () => {
			const at = this.#surfaces.lastIndexOf(surface);
			if (at >= 0) this.#surfaces.splice(at, 1);
			this.#settle();
		};
	}

	receive(commands: readonly RemoteCommand[]): void {
		const surface = this.#current();
		if (surface === null) return;
		let acted = false;
		for (const command of commands) {
			if (command.screen !== this.screen) continue;
			if (!commanded(surface.actions, command.action, command.value)) continue;
			this.#actedOn = command.id;
			acted = true;
		}
		if (acted) void this.look(true);
	}

	#current(): Surface | null {
		return this.offered ? (this.#surfaces.at(-1) ?? null) : null;
	}

	#settle(): void {
		this.#settleQuiet();
		if (this.#current() !== null) {
			this.#askMachine();
			this.#timer ??= setInterval(() => void this.look(false), LOOK_EVERY_MS);
			void this.look(true);
			return;
		}
		if (this.#timer !== null) {
			clearInterval(this.#timer);
			this.#timer = null;
		}
		this.controlledBy = [];
		this.controlledSurface = null;
		if (this.#said === null) return;
		this.#said = null;
		void api.del(`/remote/screens/${this.screen}`).catch(() => {});
	}

	#settleQuiet(): void {
		if (this.holdingBack) {
			if (this.#quietTimer !== null) return;
			this.#quietTimer = setInterval(() => void this.#sayQuiet(), REPORT_EVERY_MS);
			void this.#sayQuiet();
			return;
		}
		if (this.#quietTimer !== null) {
			clearInterval(this.#quietTimer);
			this.#quietTimer = null;
		}
		if (!this.#saidQuiet) return;
		this.#saidQuiet = false;
		void api.del(`/remote/quiet/${this.screen}`).catch(() => {});
	}

	async #sayQuiet(): Promise<void> {
		this.#saidQuiet = true;
		try {
			await api.put(`/remote/quiet/${this.screen}`);
		} catch {}
	}

	#askMachine(): void {
		if (this.#askedMachine || !this.#app()) return;
		this.#askedMachine = true;
		void this.#machineName()
			.then((name) => {
				this.#machine = name;
				if (name !== null) void this.look(false);
			})
			.catch(() => {});
	}

	#report(surface: Surface, state: ScreenState): ScreenReport {
		const app = this.#app();
		const supports: RemoteAction[] = offerable(surface.actions).filter(
			(action) => action !== 'player.fill'
		);
		return {
			label: labelFor(app, this.#agent(), this.#machine),
			surface: surface.kind,
			app,
			playing: state.playing,
			position: seconds(state.position) ?? 0,
			length: seconds(state.length),
			file: state.file,
			volume: Math.min(100, Math.max(0, Math.round(state.volume))),
			muted: state.muted,
			supports,
			acted_on: this.#actedOn,
			cells: state.cells ?? 0,
			focused: state.focused ?? null,
			...this.#extras(state)
		};
	}

	#extras(state: ScreenState): Extras {
		const qualities = choices(state.qualities);
		const layouts = choices(state.layouts);
		return {
			repeat: state.repeat ?? null,
			shuffle: state.shuffle ?? null,
			loop_marks: Math.min(2, Math.max(0, state.loop_marks ?? 0)),
			qualities,
			quality: place(state.quality, qualities),
			favorite: state.favorite ?? null,
			count: state.count ?? null,
			timer: state.timer ?? null,
			every_cell: state.every_cell ?? false,
			cell_held: state.cell_held ?? null,
			cell_muted: state.cell_muted ?? null,
			layouts,
			layout: place(state.layout, layouts),
			presets: choices(state.presets),
			cell_files: (state.cell_files ?? []).slice(0, state.cells ?? 0)
		};
	}

	async look(now: boolean): Promise<void> {
		const surface = this.#current();
		if (surface === null) return;
		const state = surface.state();
		const report = this.#report(surface, state);
		const key = JSON.stringify({ ...report, position: 0 });
		const at = this.#now();
		const said = this.#said;
		const carried =
			said === null ? 0 : said.position + (said.playing ? Math.max(0, (at - said.at) / 1000) : 0);
		const due =
			now ||
			said === null ||
			key !== said.report ||
			at - said.at >= REPORT_EVERY_MS ||
			Math.abs(report.position - carried) > DRIFT_SECONDS;
		if (!due) return;
		this.#said = { report: key, position: report.position, playing: report.playing, at };
		try {
			await api.post(`/remote/screens/${this.screen}`, { body: report });
			if (this.controlledBy.length > 0) void this.#readControllers();
		} catch {}
	}
}

export const screenOffer = new ScreenOffer();
