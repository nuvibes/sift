import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Level = components['schemas']['LevelView'];

type Measurement = components['schemas']['MeasurementView'];

export type Recommendation = components['schemas']['RecommendationView'];

export type SelfTest = components['schemas']['SelfTestView'];

export const POLL_MS = 1500;

export async function startSelfTest(): Promise<SelfTest> {
	return api.post<SelfTest>('/performance/self-test', { body: {} });
}

export async function fetchSelfTest(): Promise<SelfTest> {
	return api.get<SelfTest>('/performance/self-test');
}
