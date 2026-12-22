/* Asking the server what a compression would do, and then asking it to do it. */

import { api, fetchInSession } from '$lib/api/client';
import type { components } from '$lib/api/schema';

/** The named targets. `custom` carries its number in the request instead of in a setting. */
export type Preset = 'small' | 'standard' | 'large' | 'very_large' | 'custom';

export type CompressRequest = components['schemas']['CompressRequest'];

/** What will happen to one file. Every field beyond the id is the server's own answer. */
export type FileVerdict = components['schemas']['FileVerdict'];

export type Preflight = components['schemas']['Preflight'];

export type CompressStarted = components['schemas']['CompressStarted'];

export async function preflight(request: CompressRequest): Promise<Preflight> {
	return api.post<Preflight>('/compress/preflight', { body: request });
}

export async function start(request: CompressRequest): Promise<CompressStarted> {
	return api.post<CompressStarted>('/compress', { body: request });
}

export type SampleStarted = components['schemas']['SampleStarted'];

/** Ask for a few seconds encoded the way the whole file would be. Returns the job to watch. */
export async function sample(assetId: string, request: CompressRequest): Promise<SampleStarted> {
	return api.post<SampleStarted>(`/assets/${encodeURIComponent(assetId)}/compress/sample`, {
		body: request
	});
}

/** Where the finished sample is readable. Answers 404 until the encode has produced it. */
export function sampleUrl(jobId: string): string {
	return `/api/compress/samples/${encodeURIComponent(jobId)}`;
}

/** Wait for a sample to exist, or give up. */
export async function waitForSample(jobId: string, attempts = 60): Promise<boolean> {
	for (let tried = 0; tried < attempts; tried += 1) {
		try {
			const response = await fetchInSession(sampleUrl(jobId), {
				method: 'GET',
				headers: { Range: 'bytes=0-0' }
			});
			if (response.ok || response.status === 206) return true;
		} catch {
			// A dropped request while the encode runs is not an answer. Keep asking.
		}
		await new Promise((wake) => setTimeout(wake, 1000));
	}
	return false;
}

/** A byte count as somebody reads it. Whole numbers above ten, one decimal below. */
export function megabytes(value: number): string {
	const size = value / (1024 * 1024);
	return size >= 10 ? `${Math.round(size)} MB` : `${size.toFixed(1)} MB`;
}
