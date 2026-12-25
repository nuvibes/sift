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

/** Wait for a sample, and answer how many bytes it is (0 where the answer doesn't say), or null
 * once its task failed or after the last try. A busy computer takes over a minute. */
export async function waitForSample(jobId: string, attempts = 600): Promise<number | null> {
	for (let tried = 0; tried < attempts; tried += 1) {
		try {
			const response = await fetchInSession(sampleUrl(jobId), {
				method: 'GET',
				headers: { Range: 'bytes=0-0' }
			});
			if (response.ok) return Number(response.headers.get('Content-Range')?.split('/')[1]) || 0;
			if (response.status === 410) return null;
		} catch {
			// A dropped request while the encode runs is not an answer. Keep asking.
		}
		await new Promise((wake) => setTimeout(wake, 1000));
	}
	return null;
}

/** What the whole copy weighs at the sample's quality, or null where that can't be told. */
export function wholeCopy(sampleBytes: number, started: SampleStarted): number | null {
	if (!sampleBytes || !started.whole_over_sample) return null;
	return sampleBytes * started.whole_over_sample + started.sound_bytes;
}
