export const TO_NAME = 'faces-to-name';
export const DUPLICATES = 'duplicates';

export function chainHref(key: string): string {
	return `/organize/${DUPLICATES}/${key}`;
}

export function pileHref(pile: { id: string; status?: string | null }): string {
	return `/organize/${TO_NAME}/${pile.id}`;
}
