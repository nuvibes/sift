export const CONSTANT = /^[A-Z][A-Z0-9_]*$/;

export const SPELLED: Readonly<Record<string, string>> = { NA: 'Not applicable' };

export function constantSaid(value: unknown): string {
	const text = String(value);
	if (Object.hasOwn(SPELLED, text)) return SPELLED[text];
	if (!CONSTANT.test(text)) return text;
	const spaced = text.replace(/_/g, ' ');
	return spaced.charAt(0) + spaced.slice(1).toLowerCase();
}
