// SPDX-License-Identifier: AGPL-3.0-or-later

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Filing = components['schemas']['FiledUnder'];

export function filingLabel(filing: Filing): string {
	if (filing.site && filing.username) return `${filing.username} on ${filing.site}`;
	if (filing.site) return filing.site;
	if (filing.username) return `${filing.username}, on a Site that was deleted`;
	return 'a Site that was deleted';
}

export function filingName(filing: Filing): string {
	return filing.site ?? filingLabel(filing);
}

export function filingRemovalLabel(filing: Filing): string {
	return `Remove this file from ${filingLabel(filing)}`;
}

export async function filingsOf(assetId: string): Promise<Filing[]> {
	return await api.get<Filing[]>(`/assets/${assetId}/filings`);
}

export async function removeFiling(assetId: string, usernameId: string): Promise<void> {
	await api.del(`/assets/${assetId}/filings/${usernameId}`);
}
