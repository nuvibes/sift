import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export const WATERMARKS_ENABLED_KEY = 'watermarks.enabled';

export const WATERMARKS_READ_ON_IMPORT_KEY = 'watermarks.read_on_import';

export const WATERMARKS_DEVICE_KEY = 'watermarks.device';

export const FETCHING_MODELS = 'watermark_fetch_models';

export type WatermarkStatus = components['schemas']['WatermarkStatus'];
export type ReadingsRemoved = components['schemas']['ReadingsRemoved'];

interface JobStarted {
	job_id: string;
}

export function watermarkStatus(): Promise<WatermarkStatus> {
	return api.get<WatermarkStatus>('/watermarks/status');
}

export function fetchWatermarkModels(again = false): Promise<JobStarted> {
	return api.post<JobStarted>('/watermarks/models/fetch', again ? { query: { again: true } } : {});
}

export function forgetWatermarkReads(): Promise<ReadingsRemoved> {
	return api.del<ReadingsRemoved>('/watermarks/reads');
}
