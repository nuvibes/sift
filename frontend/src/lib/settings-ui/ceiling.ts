/* The words of a number Sift chooses on Automatic and a person caps on Manual. */
import type { SettingEntry } from '$lib/settings-ui/settings';

/** What is stored for a setting on Automatic. */
export const AUTOMATIC = 0;

export const CEILING = {
	options: [
		{ value: 'automatic', label: 'Automatic' },
		{ value: 'manual', label: 'Manual' }
	],
	/** The choice's own name, since the row's label names the number. */
	choice: (label: string) => `${label}: Automatic or Manual`,
	why: 'Choose Manual to set this yourself.',
	/** The line under a row: where Automatic's number is from, or what it would be. */
	line(entry: SettingEntry, onAutomatic: boolean): string | undefined {
		const found = entry.automatic;
		if (!found) return undefined;
		const unit = entry.unit === '%' ? '%' : '';
		if (found.highest) {
			return onAutomatic
				? `Automatic uses the benchmark's result for each network share, from ${found.number} to ${found.highest}.`
				: `The benchmark's results are from ${found.number} to ${found.highest}, depending on the network share.`;
		}
		if (onAutomatic) return found.measured ? "This is the benchmark's result." : undefined;
		return found.measured
			? `The benchmark's result is ${found.number}${unit}.`
			: `Automatic would use ${found.number}${unit}.`;
	}
};
