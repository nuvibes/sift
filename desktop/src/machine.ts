import { execFile } from 'node:child_process';
import * as os from 'node:os';

export interface LocalCard {
	name: string | null;
	vram_bytes: number | null;
}

export interface LocalMachine {
	cpu_model: string | null;
	thread_count: number;
	installed_ram_bytes: number | null;
	gpu_cards: LocalCard[];
}

const QUERY_TIMEOUT_MS = 4000;

export type Ask = (file: string, args: string[]) => Promise<string | null>;

const askWindows: Ask = (file, args) =>
	new Promise((answer) => {
		execFile(file, args, { timeout: QUERY_TIMEOUT_MS, windowsHide: true }, (error, out) =>
			answer(error ? null : out)
		);
	});

let remembered: number | null | undefined;

export function forgetMemory(): void {
	remembered = undefined;
}

export async function installedMemory(ask: Ask = askWindows): Promise<number | null> {
	if (remembered !== undefined) return remembered;
	remembered = null;
	if (process.platform === 'win32') {
		const said = await ask('powershell.exe', [
			'-NoProfile',
			'-NonInteractive',
			'-Command',
			'(Get-CimInstance Win32_PhysicalMemory | Measure-Object -Property Capacity -Sum).Sum'
		]);
		const bytes = said === null ? Number.NaN : Number(said.trim());
		if (Number.isFinite(bytes) && bytes > 0) {
			remembered = bytes;
			return remembered;
		}
	}
	const known = os.totalmem();
	remembered = known > 0 ? known : null;
	return remembered;
}

const NOT_REALLY_A_CARD = 'microsoft ';

const ADAPTER_RAM_CAP = 4293918720;

const ADAPTER_QUERY =
	'$mem = @{};' +
	' Get-ItemProperty' +
	" 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*'" +
	' -ErrorAction SilentlyContinue | ForEach-Object {' +
	" if ($_.DriverDesc -and $_.'HardwareInformation.qwMemorySize')" +
	" { $mem[$_.DriverDesc] = $_.'HardwareInformation.qwMemorySize' } };" +
	' Get-CimInstance Win32_VideoController | ForEach-Object {' +
	" '{0}|{1}|{2}|{3}' -f $_.Name, $_.DriverVersion, $mem[$_.Name], $_.AdapterRAM }";

function asBytes(field: string | undefined): number | null {
	const value = Number((field ?? '').trim());
	return Number.isFinite(value) && value > 0 ? value : null;
}

export function cardFrom(line: string): LocalCard | null {
	const parts = line.split('|').map((part) => part.trim());
	const name = parts[0] ? parts[0] : null;
	if (name === null || name.toLowerCase().startsWith(NOT_REALLY_A_CARD)) return null;
	const recorded = asBytes(parts[2]);
	const capped = asBytes(parts[3]);
	const vram = recorded ?? (capped !== null && capped < ADAPTER_RAM_CAP ? capped : null);
	return { name, vram_bytes: vram };
}

export async function graphicsCards(ask: Ask = askWindows): Promise<LocalCard[]> {
	if (process.platform !== 'win32') return [];
	const said = await ask('powershell.exe', [
		'-NoProfile',
		'-NonInteractive',
		'-Command',
		ADAPTER_QUERY
	]);
	if (said === null) return [];
	return said
		.split(/\r?\n/)
		.map((line) => cardFrom(line))
		.filter((card): card is LocalCard => card !== null);
}

const LONGEST_NAME = 63;

export function machineName(read: () => string = os.hostname): string | null {
	const name = read().trim().slice(0, LONGEST_NAME);
	return name === '' ? null : name;
}

export async function thisMachine(ask: Ask = askWindows): Promise<LocalMachine> {
	const processors = os.cpus();
	const [memory, cards] = await Promise.all([installedMemory(ask), graphicsCards(ask)]);
	return {
		cpu_model: processors[0]?.model?.trim() || null,
		thread_count: processors.length,
		installed_ram_bytes: memory,
		gpu_cards: cards
	};
}
