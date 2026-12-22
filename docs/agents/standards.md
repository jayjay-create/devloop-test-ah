<!-- devloop: 0.242.0 1664125 -->
# Coding standards

- A test of behaviour with several variants (encodings, signs, blanks on either side, number types) uses an input on which the wrong variant gives a different result.
- Input read from a file that does not have the expected shape is rejected with a message; only what the spec allows to be ignored (empty lines, surrounding blanks, further columns) is dropped silently.
- A command line argument that starts with `-` and is not a known option prints the usage line and ends with 2; it is never taken as a file path.
