export const ASPECTS = [
	{ id: 'dynamic', label: 'Dynamic', ratio: null },
	{ id: 'wide', label: 'Widescreen (16:9)', ratio: 16 / 9 },
	{ id: 'tall', label: 'Portrait (9:16)', ratio: 9 / 16 },
	{ id: 'square', label: 'Square (1:1)', ratio: 1 },
	{ id: 'classic', label: 'Classic (4:3)', ratio: 4 / 3 },
	{ id: 'cinema', label: 'Cinema (21:9)', ratio: 21 / 9 }
] as const;

export type AspectId = (typeof ASPECTS)[number]['id'];

export const DEFAULT_ASPECT: AspectId = 'dynamic';

export function isAspect(value: unknown): value is AspectId {
	return typeof value === 'string' && ASPECTS.some((one) => one.id === value);
}

export function ratioOf(id: AspectId): number | null {
	return ASPECTS.find((one) => one.id === id)?.ratio ?? null;
}

export function aspectLabel(id: AspectId): string {
	return ASPECTS.find((one) => one.id === id)?.label ?? 'Dynamic';
}
