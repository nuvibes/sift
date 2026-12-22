// SPDX-License-Identifier: AGPL-3.0-or-later
/* "Create a person" from facial fingerprints, for every screen that offers it: where the server
   says somebody already answers to the name, the question is asked and the answer sent. */
import { ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { makePersonFromFingerprints, type FingerprintsAnswer } from './fingerprint-offers';

export type Namesake = components['schemas']['Namesake'];

/** Whom the faces went to, and whether that was somebody already here. */
export interface FromFingerprints {
	id: string;
	name: string;
	joined: boolean;
}

/* The people a refused create asks about; none for any other failure. */
function namesakesOf(error: unknown): Namesake[] {
	if (!(error instanceof ApiError) || error.status !== 409) return [];
	return (error.body as Partial<components['schemas']['NameTakenView']> | undefined)?.people ?? [];
}

/** One screen's question, drawn by `NamesakeDialog`. */
export class NamesakeQuestion {
	open = $state(false);
	/** The name the fingerprints came with. */
	name = $state('');
	people = $state.raw<Namesake[]>([]);
	#answer: ((given: FingerprintsAnswer | null) => void) | null = null;

	/** Create the person, asking first where the name is taken; null when the question is canceled. */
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
