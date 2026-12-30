# Leaked passwords

`leaked_passwords.txt.gz` holds 46,483 passwords that appeared in data leaks. Sign-up and password reset refuse
them. The list is kept inside the product, so checking a password never sends anything out of the region.

| | |
| --- | --- |
| Source | `Passwords/Common-Credentials/100k-most-used-passwords-NCSC.txt` in [SecLists](https://github.com/danielmiessler/SecLists), at commit `1a7bb9127eca9e6ff2fc0301c597fe6e16a0cb56` (November 19, 2025) |
| Origin | The UK National Cyber Security Centre's list of the 100,000 passwords seen most often in Have I Been Pwned |
| License | MIT, see `LICENSE-SecLists.txt` |
| Taken on | December 30, 2026 |

Only passwords of 8 characters or more are kept, because shorter ones are refused anyway. They are normalized
(Unicode NFKC), written in lower case, sorted and compressed with gzip.

To check a bigger list as well, such as one downloaded from Have I Been Pwned, set `LEAKED_PASSWORDS_FILE` to a
file with one password per line.
