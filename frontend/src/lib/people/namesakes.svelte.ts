// SPDX-License-Identifier: AGPL-3.0-or-later
import { ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { makePersonFromFingerprints, type FingerprintsAnswer } from './fingerprint-offers';

export type Namesake = components['schemas']['Namesake'];

export interface FromFingerprints {
	id: string;
	name: string;
	joined: boolean;
}

function namesakesOf(error: unknown): Namesake[] {
	if (!(error instanceof ApiError) || error.status !== 409) return [];
	return (error.body as Partial<components['schemas']['NameTakenView']> | undefined)?.people ?? [];
}

export class NamesakeQuestion {
	open = $state(false);
	name = $state('');
	people = $state.raw<Namesake[]>([]);
	#answer: ((given: FingerprintsAnswer | null) => void) | null = null;

	async create(entryId: string, name: string): Promise<FromFingerprints | null> {
		try {
			return { id: await makePersonFromFingerprints(entryId), name, joined: false };
		} catch (error) {
			const people = namesakesOf(error);
			if (people.length === 0) throw error;
			const answer = await this.#ask(name, people);
			if (!answer) return null;
			const id = await makePersonFromFingerprints(entryId, answer);
			if ('another' in answer) return { id, name, joined: false };
			return { id, name: people.find((one) => one.id === id)?.name ?? name, joined: true };
		}
	}

	#ask(name: string, people: Namesake[]): Promise<FingerprintsAnswer | null> {
		this.settle(null);
		this.name = name;
		this.people = people;
		return new Promise((resolve) => {
			this.#answer = resolve;
			this.open = true;
		});
	}

	settle(given: FingerprintsAnswer | null): void {
		const answer = this.#answer;
		this.#answer = null;
		this.open = false;
		answer?.(given);
	}
}
