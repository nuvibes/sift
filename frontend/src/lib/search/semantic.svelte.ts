import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export const SEMANTIC_ENABLED_KEY = 'semantic.enabled';

export const SEMANTIC_DEVICE_KEY = 'semantic.device';

export type SemanticStatus = components['schemas']['SemanticStatus'];

interface JobStarted {
	job_id: string;
}

export type IndexRemoved = components['schemas']['IndexRemoved'];

export function semanticStatus(): Promise<SemanticStatus> {
	return api.get<SemanticStatus>('/semantic/status');
}

export function fetchSemanticModels(again = false): Promise<JobStarted> {
	return api.post<JobStarted>('/semantic/models/fetch', again ? { query: { again: true } } : {});
}

export function removeSemanticIndex(): Promise<IndexRemoved> {
	return api.del<IndexRemoved>('/semantic/index');
}

export type SemanticSwitch = components['schemas']['SemanticSwitch'];
export type SwitchStarted = components['schemas']['SwitchStarted'];

export function semanticHeldBack(
	limit: number,
	offset: number
): Promise<components['schemas']['HeldBackFiles']> {
	return api.get('/semantic/switch/held-back', { query: { limit, offset } });
}

export function startSemanticSwitch(): Promise<SwitchStarted> {
	return api.post<SwitchStarted>('/semantic/switch');
}

export function switchSemanticNow(): Promise<SwitchStarted> {
	return api.post<SwitchStarted>('/semantic/switch/now');
}

export function stopSemanticSwitch(): Promise<SwitchStarted> {
	return api.del<SwitchStarted>('/semantic/switch');
}

export const FETCHING_MODELS = 'semantic_fetch_models';

export type SimilarItem = components['schemas']['SimilarItem'];

export type SimilarPage = components['schemas']['SimilarPage'];

export function findSimilar(assetId: string, signal?: AbortSignal): Promise<SimilarPage> {
	return api.get<SimilarPage>(`/assets/${encodeURIComponent(assetId)}/similar`, { signal });
}

export type SemanticCoverage = components['schemas']['SemanticCoverage'];

export function semanticCoverage(): Promise<SemanticCoverage> {
	return api.get<SemanticCoverage>('/semantic/coverage');
}

export type SemanticAvailable = components['schemas']['SemanticAvailable'];

export function prepareByLook(): void {
	api.post('/semantic/prepare').catch(() => undefined);
}

export function semanticAvailable(): Promise<SemanticAvailable> {
	return api.get<SemanticAvailable>('/semantic/available');
}
