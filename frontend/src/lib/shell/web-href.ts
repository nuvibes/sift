/**
 * An address as a link to another site may carry it: itself when it is a web address, else nothing,
 * which draws the words without a link. Any other scheme asks the computer to open a program.
 */
export function webHref(address: string | null | undefined): string | undefined {
	if (!address) return undefined;
	return /^https?:\/\//i.test(address.trim()) ? address : undefined;
}
