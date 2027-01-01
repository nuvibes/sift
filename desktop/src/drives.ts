import { execFile } from 'node:child_process';

export type DriveKindAsker = (letter: string) => Promise<string | null>;

const ASK_TIMEOUT_MS = 10_000;

const askWindows: DriveKindAsker = (letter) =>
	new Promise((resolve) => {
		execFile(
			'powershell.exe',
			[
				'-NoProfile',
				'-NonInteractive',
				'-Command',
				`([System.IO.DriveInfo]::new('${letter}:\\')).DriveType`
			],
			{ timeout: ASK_TIMEOUT_MS, windowsHide: true },
			(error, stdout) => resolve(error ? null : stdout.trim())
		);
	});

export const KEEP_IT_HERE =
	"Choose a folder on one of this device's own drives for your library. Your photos and videos can be on a network share, but Sift's database can't.";

export async function isRemoteDrive(
	target: string,
	ask: DriveKindAsker = askWindows
): Promise<boolean> {
	if (target.startsWith('\\\\') || target.startsWith('//')) return true;
	const letter = /^([A-Za-z]):/.exec(target)?.[1];
	if (letter === undefined) return false;
	const kind = await ask(letter.toUpperCase());
	return kind !== null && kind.trim().toLowerCase() === 'network';
}
