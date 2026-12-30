/* Asking the server what a compression would do, and then asking it to do it. */

import { api, fetchInSession } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { inChunks, type Stopped } from './bulk';

/** The named targets. `custom` carries its number in the request instead of in a setting. */
export type Preset = 'small' | 'standard' | 'large' | 'very_large' | 'custom';

export type CompressRequest = components['schemas']['CompressRequest'];

/** What will happen to one file. Every field beyond the id is the server's own answer. */
export type FileVerdict = components['schemas']['FileVerdict'];

export type Preflight = components['schemas']['Preflight'];

export type CompressStarted = components['schemas']['CompressStarted'];

/** The request for the files of each chunk, as many as one may name. */
function eachOf(request: CompressRequest): CompressRequest[] {
	return inChunks(request.asset_ids).map((asset_ids) => ({ ...request, asset_ids }));
}

export async function preflight(request: CompressRequest): Promise<Preflight> {
	const answers: Preflight[] = [];
	for (const body of eachOf(request))
		answers.push(await api.post<Preflight>('/compress/preflight', { body }));
	return answers.reduce((one, next) => ({
		target_bytes: one.target_bytes,
		files: [...one.files, ...next.files],
		eligible_count: one.eligible_count + next.eligible_count,
		unreachable_count: one.unreachable_count + next.unreachable_count,
		copy_only_count: one.copy_only_count + next.copy_only_count,
		audio_conversion_count: one.audio_conversion_count + next.audio_conversion_count,
		// The smallest every file could meet: none where every file meets the target already.
		suggested_target_bytes:
			Math.max(one.suggested_target_bytes ?? 0, next.suggested_target_bytes ?? 0) || null
	}));
}

/** Start on every file. A request refused after another went through is `failure`: the files before
 * it are being compressed, and `unsent` of them are not. */
export async function start(
	request: CompressRequest
): Promise<Omit<CompressStarted, 'job_ids'> & Stopped & { unsent: number }> {
	const done = { started: 0, skipped: 0, unsent: 0 };
	let sent = 0;
	for (const body of eachOf(request)) {
		try {
			const answer = await api.post<CompressStarted>('/compress', { body });
			done.started += answer.started;
			done.skipped += answer.skipped;
		} catch (failure) {
			if (sent === 0) throw failure;
			return { ...done, unsent: request.asset_ids.length - sent, failure };
		}
		sent += body.asset_ids.length;
	}
	return done;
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
