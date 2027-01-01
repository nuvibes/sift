// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { heldFaces } from '$lib/people/thin-fingerprints';

export function fingerprintQuestion(offer: Asked): string {
	if (!offer.source) {
		return `This group looks like ${offer.name}, from a facial fingerprints file. Create a Person for them?`;
	}
	const held = offer.faces ? ` (${heldFaces(offer.faces, offer.confirmed)})` : '';
	return `This group looks like ${offer.name}, from ${offer.source}${held}. Create a Person for them?`;
}

export type FingerprintOffer = components['schemas']['FingerprintOfferView'];
type Asked = Pick<FingerprintOffer, 'name'> & Partial<FingerprintOffer>;

export async function fingerprintOffers(): Promise<Map<string, FingerprintOffer>> {
	try {
		const answer = await api.get<components['schemas']['FingerprintOffers']>(
			'/faces/fingerprints/offers'
		);
		return new Map(answer.items.map((offer) => [offer.pile_id, offer]));
	} catch {
		return new Map();
	}
}

export type WaitingFingerprints = components['schemas']['WaitingFingerprints'];

export async function waitingFingerprints(): Promise<WaitingFingerprints> {
	return api.get<WaitingFingerprints>('/faces/fingerprints/waiting');
}

export async function removeWaitingFingerprints(entryId: string): Promise<void> {
	await api.del(`/faces/fingerprints/waiting/${encodeURIComponent(entryId)}`);
}

export type FingerprintsAnswer = { join: string } | { another: true };

export async function makePersonFromFingerprints(
	entryId: string,
	answer?: FingerprintsAnswer
): Promise<string> {
	const made = await api.post<components['schemas']['MadeFromFingerprints']>(
		`/faces/fingerprints/${encodeURIComponent(entryId)}/person`,
		...(answer ? [{ body: answer }] : [])
	);
	return made.person_id;
}
