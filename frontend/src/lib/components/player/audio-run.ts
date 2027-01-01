export const MOST_PASSED = 50;

export type Onward = (from: string) => string | null | Promise<string | null>;

interface Walked {
	id: string;
	media_type: string;
}

export async function firstClip<File extends Walked>(
	id: string,
	onward: Onward,
	recordOf: (id: string) => Promise<File>
): Promise<File | null> {
	let file = await recordOf(id);
	const passed = new Set<string>();
	while (file.media_type !== 'video') {
		passed.add(file.id);
		if (passed.size > MOST_PASSED) return null;
		const next = await onward(file.id);
		if (next === null || passed.has(next)) return null;
		file = await recordOf(next);
	}
	return file;
}
