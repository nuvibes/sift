export const CATEGORIES = ['primitive', 'control', 'surface', 'composition', 'shell'] as const;
export type DesignCategory = (typeof CATEGORIES)[number];

export interface DesignEntry {
	readonly name: string;
	readonly category: DesignCategory;
	readonly role: string;
	readonly basis: string;
	readonly states?: readonly string[];
}

export const specimenId = (name: string): string => name.toLowerCase();

export const BASIS_PART =
	/^(bits-ui:[A-Z][A-Za-z]+|site:<[a-z]+(?: [^>]+)?>|composes:[A-Z][A-Za-z]+(?:,[A-Z][A-Za-z]+)*|own)$/;
