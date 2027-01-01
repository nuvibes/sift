// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type FingerprintSubscription = components['schemas']['FingerprintSubscription'];
type Asked = components['schemas']['FingerprintSubscriptionAsked'];
type Unsubscribed = components['schemas']['FingerprintUnsubscribed'];

export async function subscriptions(): Promise<FingerprintSubscription[]> {
	return (await api.get('/faces/subscriptions')).items;
}

export async function subscribe(name: string, address: string): Promise<Asked> {
	return api.post('/faces/subscriptions', { body: { name, address } });
}

export async function pauseSubscription(id: string, paused: boolean): Promise<void> {
	await api.patch(`/faces/subscriptions/${encodeURIComponent(id)}`, { body: { paused } });
}

export async function checkSubscription(id: string): Promise<Asked> {
	return api.post(`/faces/subscriptions/${encodeURIComponent(id)}/check`);
}

export async function unsubscribe(id: string, keep: boolean): Promise<Unsubscribed> {
	return api.del(`/faces/subscriptions/${encodeURIComponent(id)}`, {
		query: { keep }
	});
}
