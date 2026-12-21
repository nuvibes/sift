// SPDX-License-Identifier: AGPL-3.0-or-later
/* Subscribing to a facial fingerprints file somebody publishes at an https address. The address
 * goes in once and never comes back: a row carries its host alone. */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type FingerprintSubscription = components['schemas']['FingerprintSubscription'];
type Asked = components['schemas']['FingerprintSubscriptionAsked'];
type Unsubscribed = components['schemas']['FingerprintUnsubscribed'];

/* Every subscription, newest first. Admin only, as the pane is. */
export async function subscriptions(): Promise<FingerprintSubscription[]> {
	return (await api.get<components['schemas']['FingerprintSubscriptions']>('/faces/subscriptions'))
		.items;
}

/* Keep an address under a name; the first check is queued at once while faces are on. */
export async function subscribe(name: string, address: string): Promise<Asked> {
	return api.post<Asked>('/faces/subscriptions', { body: { name, address } });
}

export async function pauseSubscription(id: string, paused: boolean): Promise<void> {
	await api.patch(`/faces/subscriptions/${encodeURIComponent(id)}`, { body: { paused } });
}

export async function checkSubscription(id: string): Promise<Asked> {
	return api.post<Asked>(`/faces/subscriptions/${encodeURIComponent(id)}/check`);
}

/* Stop asking and forget the address; `keep` false takes out the file it brought, with an Undo. */
export async function unsubscribe(id: string, keep: boolean): Promise<Unsubscribed> {
	return api.del<Unsubscribed>(`/faces/subscriptions/${encodeURIComponent(id)}`, {
		query: { keep }
	});
}
