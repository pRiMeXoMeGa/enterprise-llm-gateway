# Languages

The product starts in English. Arabic can be added later by translating one set of files, with no change to the code.

## What is built in from the start

| Part | How it works |
| --- | --- |
| Website texts | Every text sits in a language file, never in the page code |
| Page direction | The whole page turns around for right-to-left languages. Layouts say "start" and "end", never "left" and "right" |
| Dates, numbers and money | Shown in the style of the chosen language |
| Plurals | Follow each language's rules. Arabic has six forms, English has two |
| Error messages | The API sends a fixed code. The website shows the text for that code in the person's language |
| Emails and alerts | Templates for each language, using the person's own setting |
| Language setting | One default for each organization, and each person can choose their own |
| Missing translation | Falls back to English |

## Prompts and replies

People can write to models in Arabic from the first day, even while the website is in English. Each message finds its own direction, so Arabic and English can appear in the same conversation. Search must also work with Arabic text.

## What stays in English

API field names, error codes, audit log codes and developer documentation.

## Rules while building

- No fixed text in page code. A test stops a page that has it.
- A misspelled text name stops the build.
- Every language file must have the same texts.
- Every page is checked once from right to left, using a made-up test language, before Arabic exists.
  The test language is `ar-XB`: English, with every text marked as right to left. Open any page with `?lang=ar-XB` to see it.
- The checks live in `web/admin/src/rules.test.ts`. They run with every build: text written straight into a page, the words left and right in styles, and language files with missing texts each stop it.
- Charts, arrows and progress bars turn around too. Logos, code and phone numbers do not.
- Leave space for longer text, and choose a font that also covers Arabic.

## Adding Arabic later

1. Translate the language file and the email templates.
2. Have a native speaker check them on real pages.
3. Add Arabic to the list of languages.

## Test results

Tested on December 28, 2026, with i18next 27.2, react-i18next 18.0 and a small sample page.

- The same page appeared correctly in English and in Arabic from right to left
- Arabic plurals were correct
- A missing language fell back to English
- A misspelled text name stopped the build
