export const PUBLIC_ADDRESS_KEY = 'network.public_address';

export interface InviteLink {
	link: string;
	homeOnly: boolean;
}

export function inviteLink(token: string, publicAddress: unknown, origin: string): InviteLink {
	const host = typeof publicAddress === 'string' ? publicAddress.trim() : '';
	const base = host ? `https://${host}` : origin;
	return { link: `${base}/invite#${token}`, homeOnly: !host };
}
