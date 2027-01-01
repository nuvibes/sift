export function webHref(address: string | null | undefined): string | undefined {
	if (!address) return undefined;
	return /^https?:\/\//i.test(address.trim()) ? address : undefined;
}
