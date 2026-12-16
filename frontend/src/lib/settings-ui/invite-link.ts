/* The address of an invite link. The token rides in the fragment, which no server is sent. */

export const PUBLIC_ADDRESS_KEY = 'network.public_address';

export interface InviteLink {
	link: string;
	/** No public address is set, so the link only opens on this network. */
	homeOnly: boolean;
}

/** `publicAddress` is the setting's value: a host name, or empty. */
export function inviteLink(token: string, publicAddress: unknown, origin: string): InviteLink {
	const host = typeof publicAddress === 'string' ? publicAddress.trim() : '';
	const base = host ? `https://${host}` : origin;
	return { link: `${base}/invite#${token}`, homeOnly: !host };
}
