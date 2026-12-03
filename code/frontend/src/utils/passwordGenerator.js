const UPPERCASE_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZ';
const LOWERCASE_CHARS = 'abcdefghijkmnopqrstuvwxyz';
const DIGIT_CHARS = '23456789';
const SYMBOL_CHARS = '!@#$%^&*-_=+?';
const ALL_CHARS = UPPERCASE_CHARS + LOWERCASE_CHARS + DIGIT_CHARS + SYMBOL_CHARS;

function randomIndex(max) {
    if (!Number.isInteger(max) || max <= 0) {
        throw new RangeError('max must be a positive integer.');
    }
    const cryptoApi = globalThis.crypto;
    if (!cryptoApi || typeof cryptoApi.getRandomValues !== 'function') {
        throw new Error('Cryptographically secure random generator is unavailable.');
    }
    const maxValid = Math.floor(0x100000000 / max) * max;
    const buffer = new Uint32Array(1);
    while (true) {
        cryptoApi.getRandomValues(buffer);
        if (buffer[0] < maxValid) {
            return buffer[0] % max;
        }
    }
}

/**
 * Generate a CSPRNG password guaranteed to satisfy uppercase, lowercase,
 * digit, symbol, and length policy without modulo bias.
 */
export function generateSecurePassword(length = 16) {
    if (!Number.isInteger(length) || length < 12 || length > 64) {
        throw new RangeError('Password length must be an integer between 12 and 64.');
    }

    const chars = [
        UPPERCASE_CHARS[randomIndex(UPPERCASE_CHARS.length)],
        LOWERCASE_CHARS[randomIndex(LOWERCASE_CHARS.length)],
        DIGIT_CHARS[randomIndex(DIGIT_CHARS.length)],
        SYMBOL_CHARS[randomIndex(SYMBOL_CHARS.length)],
    ];

    while (chars.length < length) {
        chars.push(ALL_CHARS[randomIndex(ALL_CHARS.length)]);
    }

    for (let i = chars.length - 1; i > 0; i -= 1) {
        const j = randomIndex(i + 1);
        const tmp = chars[i];
        chars[i] = chars[j];
        chars[j] = tmp;
    }

    return chars.join('');
}

/**
 * Evaluate password complexity and bcrypt 72-byte ceiling for non-color UI checklists.
 */
export function evaluatePasswordPolicy(password = '') {
    const value = typeof password === 'string' ? password : '';
    const byteLength = new TextEncoder().encode(value).length;
    const minLength = value.length >= 12;
    const maxBytes = byteLength <= 72;
    const hasUpper = /[A-Z]/.test(value);
    const hasLower = /[a-z]/.test(value);
    const hasDigit = /[0-9]/.test(value);
    const hasSymbol = /[^A-Za-z0-9\s]/.test(value);
    const noControl = !/[\x00-\x1f\x7f]/.test(value);

    return {
        minLength,
        maxBytes,
        hasUpper,
        hasLower,
        hasDigit,
        hasSymbol,
        noControl,
        isValid: minLength && maxBytes && hasUpper && hasLower && hasDigit && hasSymbol && noControl,
    };
}
