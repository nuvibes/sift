import { faultOr } from '$lib/api/fault';
import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { pageOf, type EntityKind } from '$lib/entity/related.svelte';
import { fetchSettingValues, onSettingsSaved } from '$lib/settings-ui/settings';
import { session } from '$lib/shell/session.svelte';

const SHOW_EVERY_FIELD_KEY = 'records.show_every_field';

export type FieldDescription = components['schemas']['FieldDescription'];

export type FieldKind = FieldDescription['kind'];

export type RecordSubject = components['schemas']['Subject'];

export class Fields {
	#subjects = $state<Record<string, FieldDescription[]>>({});
	loaded = $state(false);
	showEvery = $state(false);
	#asking: Promise<void> | null = null;
	#askedFor: string | null | undefined = undefined;

	async load(): Promise<void> {
		this.#asking ??= (async () => {
			this.#askedFor = session.viewer?.id ?? null;
			try {
				const answer = await api.get<components['schemas']['FieldRegistry']>('/records/fields');
				this.#subjects = answer.subjects;
			} catch {
				this.#subjects = {};
			}
			try {
				this.showEvery = (await fetchSettingValues()).get(SHOW_EVERY_FIELD_KEY) === true;
			} catch {
				this.showEvery = false;
			}
			this.loaded = true;
		})();
		return this.#asking;
	}

	of(subject: RecordSubject): FieldDescription[] {
		if (!this.loaded) void this.load();
		else if ((session.viewer?.id ?? null) !== this.#askedFor) queueMicrotask(() => this.#again());
		return this.#subjects[subject] ?? [];
	}

	drawn(subject: RecordSubject): FieldDescription[] {
		return this.of(subject).filter((one) => this.#isDrawn(one));
	}

	onRecord(subject: RecordSubject): FieldDescription[] {
		return this.of(subject).filter((one) => one.shown === 'record');
	}

	behindMore(subject: RecordSubject): FieldDescription[] {
		return this.of(subject).filter(
			(one) => one.shown === 'more' || (one.shown === 'every' && this.showEvery)
		);
	}

	#again(): void {
		if ((session.viewer?.id ?? null) === this.#askedFor || this.#asking === null) return;
		this.#asking = null;
		void this.load();
	}

	#isDrawn(one: FieldDescription): boolean {
		if (one.shown === 'elsewhere') return false;
		return one.shown !== 'every' || this.showEvery;
	}

	one(subject: RecordSubject, key: string): FieldDescription | undefined {
		return this.of(subject).find((field) => field.key === key);
	}
}

export const fields = new Fields();

export interface RecordLink {
	kind: EntityKind;
	id: string;
	href: string;
}

export function linkFor(one: FieldDescription, values: Record<string, unknown>): RecordLink | null {
	if (!one.links_to) return null;
	const id = values[`${one.key}_id`];
	if (typeof id !== 'string' || !id) return null;
	const kind = one.links_to as EntityKind;
	try {
		return { kind, id, href: pageOf(kind, id) };
	} catch {
		return null;
	}
}

export type FieldGroup = 'record' | 'media';

export function inGroup(one: FieldDescription, group: FieldGroup): boolean {
	return (one.group === 'media') === (group === 'media');
}

const MOVING_PICTURE_ONLY = ['vcodec', 'fps'];

export function appliesToKind(
	one: FieldDescription,
	mediaType: string | null | undefined
): boolean {
	if (mediaType !== 'image') return true;
	return !MOVING_PICTURE_ONLY.includes(one.key);
}

export function filledIn(value: unknown): boolean {
	if (value === null || value === undefined) return false;
	if (typeof value === 'string') return value.trim() !== '';
	if (Array.isArray(value)) return value.length > 0;
	return true;
}

export class SaveRefused extends Error {
	constructor(message: string) {
		super(message);
		this.name = 'SaveRefused';
	}
}

export function refusedField(failure: unknown): string | undefined {
	return failure instanceof ApiError && failure.status === 422 ? failure.field : undefined;
}

export function saveProblem(failure: unknown, ours = "Sift couldn't save your changes."): string {
	if (failure instanceof SaveRefused) return failure.message;
	if (failure instanceof ApiError && failure.said) return failure.message;
	if (failure instanceof ApiError && failure.status === 422 && failure.detail)
		return failure.detail;
	return faultOr(failure, ours);
}

onSettingsSaved((saved) => {
	if (SHOW_EVERY_FIELD_KEY in saved) fields.showEvery = saved[SHOW_EVERY_FIELD_KEY] === true;
});
