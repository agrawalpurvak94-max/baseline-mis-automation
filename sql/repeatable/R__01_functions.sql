-- R__01: scalar helpers mirroring phase1/wf0_logic.py (_num/_pc_code/_parse_sap_date/_norm_header/_plausible_gl_key). Deterministic, no table access.
-- Known, intentional differences vs Python float(): SQL rejects 'inf'/'nan'/underscore separators/'d' exponents (character whitelist below).
-- Functions are dropped in reverse dependency order and re-created on every change; dependent views/procedures are not schema-bound, so they are unaffected.
-- PERFORMANCE (DL-032): every function is WITH SCHEMABINDING, INLINE = OFF and written as DECLAREs + ONE final RETURN (no IF/early RETURN, no nested UDF call).
-- Measured on the real 2026-08 FBL3N (35,792 rows): automatic scalar-UDF inlining expands these expressions and is ~2x SLOWER, so it is switched off. The per-cell
-- functions take nvarchar(4000) (a staged cell is nvarchar(500): nothing is truncated). The logic is the same, character for character, as the
-- previous early-return form; parity is re-proven by the SQL harness (wf01/wf02 cases) and the real-data comparison.
DROP FUNCTION IF EXISTS mis.fn_num0;
DROP FUNCTION IF EXISTS mis.fn_sap_date;
DROP FUNCTION IF EXISTS mis.fn_sap_date_error;
DROP FUNCTION IF EXISTS mis.fn_parse_decimal;
DROP FUNCTION IF EXISTS mis.fn_pc_code;
DROP FUNCTION IF EXISTS mis.fn_plausible_gl;
DROP FUNCTION IF EXISTS mis.fn_parse_float;
DROP FUNCTION IF EXISTS mis.fn_norm_header;
DROP FUNCTION IF EXISTS mis.fn_trim;
GO
CREATE OR ALTER FUNCTION mis.fn_trim(@v nvarchar(max))
RETURNS nvarchar(max)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    -- Python str.strip() removes all Unicode whitespace; the common ones are mapped to a space first (TAB, LF, CR, NBSP)
    RETURN LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' ')));
END;
GO
-- _norm_header: collapse whitespace runs to one space, strip, lower-case
CREATE OR ALTER FUNCTION mis.fn_norm_header(@v nvarchar(4000))
RETURNS nvarchar(500)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @s nvarchar(4000) = LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' ')));
    RETURN LOWER(CAST(REPLACE(REPLACE(REPLACE(@s, N'  ', N' ' + NCHAR(1)), NCHAR(1) + N' ', N''), NCHAR(1), N'') AS nvarchar(500)));
END;
GO
-- numeric text -> float, NULL when it is not a plain number (digits, one sign, dot, exponent)
CREATE OR ALTER FUNCTION mis.fn_parse_float(@v nvarchar(4000))
RETURNS float
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @s nvarchar(500) = CAST(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))) AS nvarchar(500));
    RETURN CASE WHEN @s IS NULL OR LEN(@s) = 0 OR @s LIKE N'%[^0-9eE.+-]%' OR @s NOT LIKE N'%[0-9]%' THEN NULL ELSE TRY_CONVERT(float, @s) END;
END;
GO
-- _plausible_gl_key: integral value inside [min, max] after removing thousands commas
CREATE OR ALTER FUNCTION mis.fn_plausible_gl(@v nvarchar(4000), @min int, @max int)
RETURNS int
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @s nvarchar(500) = CAST(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(@v, N',', N''), NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))) AS nvarchar(500));
    DECLARE @f float = CASE WHEN @s IS NULL OR LEN(@s) = 0 OR @s LIKE N'%[^0-9eE.+-]%' OR @s NOT LIKE N'%[0-9]%' THEN NULL ELSE TRY_CONVERT(float, @s) END;
    RETURN CASE WHEN @f IS NULL OR @f < @min OR @f > @max OR @f <> FLOOR(@f) THEN NULL ELSE CAST(@f AS int) END;
END;
GO
-- _pc_code: plain code text ('1410.0' / ' 1410 ' -> '1410'); anything else stays as the stripped text; NULL -> ''
CREATE OR ALTER FUNCTION mis.fn_pc_code(@v nvarchar(4000))
RETURNS nvarchar(500)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @t nvarchar(500) = CAST(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))) AS nvarchar(500));
    DECLARE @f float = CASE WHEN @t IS NULL OR LEN(@t) = 0 OR @t LIKE N'%[^0-9eE.+-]%' OR @t NOT LIKE N'%[0-9]%' THEN NULL ELSE TRY_CONVERT(float, @t) END;
    RETURN CASE WHEN @v IS NULL THEN N''
                WHEN @f IS NOT NULL AND ABS(@f) < 9000000000000000000 THEN CAST(CAST(CASE WHEN ABS(@f) < 9000000000000000000 THEN @f END AS bigint) AS nvarchar(500))
                ELSE @t END;
END;
GO
-- amount text -> exact decimal (thousands commas removed); NULL when not numeric
CREATE OR ALTER FUNCTION mis.fn_parse_decimal(@v nvarchar(4000))
RETURNS decimal(38,10)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @s nvarchar(500) = CAST(REPLACE(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))), N',', N'') AS nvarchar(500));
    RETURN CASE WHEN @s IS NULL OR LEN(@s) = 0 OR @s LIKE N'%[^0-9eE.+-]%' OR @s NOT LIKE N'%[0-9]%' THEN NULL
                ELSE COALESCE(TRY_CONVERT(decimal(38,10), @s), TRY_CONVERT(decimal(38,10), TRY_CONVERT(float, @s))) END;
END;
GO
-- _parse_sap_date: 'DD.MM.YYYY' (1-2 digit day and month, 4 digit year). Two functions: the oracle's error reason, and the date.
-- The SUBSTRING lengths are clamped at 0 so that no branch can raise on a value that failed the format test (they are only USED when it passed).
CREATE OR ALTER FUNCTION mis.fn_sap_date_error(@v nvarchar(4000))
RETURNS nvarchar(200)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @t nvarchar(4000) = LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' ')));
    DECLARE @s nvarchar(100) = CAST(@t AS nvarchar(100));
    DECLARE @fmt bit = CASE WHEN @s LIKE N'[0-9].[0-9].[0-9][0-9][0-9][0-9]' OR @s LIKE N'[0-9][0-9].[0-9].[0-9][0-9][0-9][0-9]'
                              OR @s LIKE N'[0-9].[0-9][0-9].[0-9][0-9][0-9][0-9]' OR @s LIKE N'[0-9][0-9].[0-9][0-9].[0-9][0-9][0-9][0-9]' THEN 1 ELSE 0 END;
    DECLARE @p1 int = ISNULL(CHARINDEX(N'.', @s), 0);
    DECLARE @p2 int = ISNULL(CHARINDEX(N'.', @s, @p1 + 1), 0);
    DECLARE @ymd nvarchar(8) = SUBSTRING(@s, @p2 + 1, 4) + RIGHT(N'0' + SUBSTRING(@s, @p1 + 1, CASE WHEN @p2 - @p1 - 1 > 0 THEN @p2 - @p1 - 1 ELSE 0 END), 2)
                             + RIGHT(N'0' + SUBSTRING(@s, 1, CASE WHEN @p1 - 1 > 0 THEN @p1 - 1 ELSE 0 END), 2);
    RETURN CASE WHEN @t IS NULL OR LEN(@t) = 0 THEN N'blank'
                WHEN @fmt = 0 THEN N'unrecognised date format ' + @s + N' (expected DD.MM.YYYY)'
                WHEN TRY_CONVERT(date, @ymd, 112) IS NULL THEN N'invalid calendar date ' + @s
                ELSE NULL END;
END;
GO
CREATE OR ALTER FUNCTION mis.fn_sap_date(@v nvarchar(4000))
RETURNS date
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @t nvarchar(4000) = LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' ')));
    DECLARE @s nvarchar(100) = CAST(@t AS nvarchar(100));
    DECLARE @fmt bit = CASE WHEN @s LIKE N'[0-9].[0-9].[0-9][0-9][0-9][0-9]' OR @s LIKE N'[0-9][0-9].[0-9].[0-9][0-9][0-9][0-9]'
                              OR @s LIKE N'[0-9].[0-9][0-9].[0-9][0-9][0-9][0-9]' OR @s LIKE N'[0-9][0-9].[0-9][0-9].[0-9][0-9][0-9][0-9]' THEN 1 ELSE 0 END;
    DECLARE @p1 int = ISNULL(CHARINDEX(N'.', @s), 0);
    DECLARE @p2 int = ISNULL(CHARINDEX(N'.', @s, @p1 + 1), 0);
    DECLARE @ymd nvarchar(8) = SUBSTRING(@s, @p2 + 1, 4) + RIGHT(N'0' + SUBSTRING(@s, @p1 + 1, CASE WHEN @p2 - @p1 - 1 > 0 THEN @p2 - @p1 - 1 ELSE 0 END), 2)
                             + RIGHT(N'0' + SUBSTRING(@s, 1, CASE WHEN @p1 - 1 > 0 THEN @p1 - 1 ELSE 0 END), 2);
    RETURN CASE WHEN @t IS NULL OR LEN(@t) = 0 OR @fmt = 0 THEN NULL ELSE TRY_CONVERT(date, @ymd, 112) END;
END;
GO
-- _num0: blank / unparseable -> 0 (oracle behaviour for RAW TB G/H/I/J cells; a non-numeric balance is silently 0 there - flagged as a hazard in docs)
CREATE OR ALTER FUNCTION mis.fn_num0(@v nvarchar(4000))
RETURNS decimal(38,10)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @s nvarchar(500) = CAST(REPLACE(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(@v, NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))), N',', N'') AS nvarchar(500));
    RETURN COALESCE(CASE WHEN @s IS NULL OR LEN(@s) = 0 OR @s LIKE N'%[^0-9eE.+-]%' OR @s NOT LIKE N'%[0-9]%' THEN NULL
                         ELSE COALESCE(TRY_CONVERT(decimal(38,10), @s), TRY_CONVERT(decimal(38,10), TRY_CONVERT(float, @s))) END, CAST(0 AS decimal(38,10)));
END;
GO
