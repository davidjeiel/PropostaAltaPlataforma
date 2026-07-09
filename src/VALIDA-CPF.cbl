       IDENTIFICATION DIVISION.
       PROGRAM-ID. VALIDA-CPF.
       AUTHOR. Copilot.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 CPF-INPUT           PIC X(11).
       01 CPF-CHAR            PIC X.
       01 IDX                 PIC 9(2) VALUE 1.
       01 SUM-1               PIC 9(4) VALUE 0.
       01 SUM-2               PIC 9(4) VALUE 0.
       01 REM-1               PIC 9(2).
       01 REM-2               PIC 9(2).
       01 EXPECTED-1          PIC 9.
       01 EXPECTED-2          PIC 9.
       01 EXPECTED-1-CHAR     PIC X.
       01 EXPECTED-2-CHAR     PIC X.
       01 VALID-FLAG          PIC X VALUE 'N'.
       01 DIGIT-VAL           PIC 9.
       01 WEIGHT              PIC 9(2).
       01 REPEATED-DIGITS     PIC X VALUE 'N'.

       PROCEDURE DIVISION.
       MAIN.
           DISPLAY "Digite um CPF (11 digitos):"
           ACCEPT CPF-INPUT

           PERFORM CHECK-REPEATED-DIGITS
           IF REPEATED-DIGITS = 'S'
               DISPLAY "CPF invalido: digitos repetidos."
               STOP RUN
           END-IF

           PERFORM CALC-FIRST-DIGIT
           PERFORM CALC-SECOND-DIGIT

           IF VALID-FLAG = 'S'
               DISPLAY "CPF valido."
           ELSE
               DISPLAY "CPF invalido."
           END-IF

           STOP RUN.

       CHECK-REPEATED-DIGITS.
           MOVE 'N' TO REPEATED-DIGITS
           IF CPF-INPUT(1:1) = CPF-INPUT(2:1)
              AND CPF-INPUT(2:1) = CPF-INPUT(3:1)
              AND CPF-INPUT(3:1) = CPF-INPUT(4:1)
              AND CPF-INPUT(4:1) = CPF-INPUT(5:1)
              AND CPF-INPUT(5:1) = CPF-INPUT(6:1)
              AND CPF-INPUT(6:1) = CPF-INPUT(7:1)
              AND CPF-INPUT(7:1) = CPF-INPUT(8:1)
              AND CPF-INPUT(8:1) = CPF-INPUT(9:1)
              AND CPF-INPUT(9:1) = CPF-INPUT(10:1)
              AND CPF-INPUT(10:1) = CPF-INPUT(11:1)
               MOVE 'S' TO REPEATED-DIGITS
           END-IF.

       CALC-FIRST-DIGIT.
           MOVE 0 TO SUM-1
           MOVE 1 TO IDX
           PERFORM UNTIL IDX > 9
               MOVE CPF-INPUT(IDX:1) TO CPF-CHAR
               COMPUTE DIGIT-VAL = FUNCTION NUMVAL(CPF-CHAR)
               COMPUTE SUM-1 = SUM-1 + (DIGIT-VAL * (11 - IDX))
               ADD 1 TO IDX
           END-PERFORM

           COMPUTE REM-1 = FUNCTION MOD(SUM-1, 11)
           IF REM-1 < 2
               MOVE 0 TO EXPECTED-1
           ELSE
               COMPUTE EXPECTED-1 = 11 - REM-1
           END-IF

           MOVE EXPECTED-1 TO EXPECTED-1-CHAR
           IF CPF-INPUT(10:1) = EXPECTED-1-CHAR
               MOVE 'S' TO VALID-FLAG
           ELSE
               MOVE 'N' TO VALID-FLAG
           END-IF.

       CALC-SECOND-DIGIT.
           IF VALID-FLAG = 'N'
               EXIT PARAGRAPH
           END-IF

           MOVE 0 TO SUM-2
           MOVE 1 TO IDX
           PERFORM UNTIL IDX > 10
               MOVE CPF-INPUT(IDX:1) TO CPF-CHAR
               COMPUTE DIGIT-VAL = FUNCTION NUMVAL(CPF-CHAR)
               COMPUTE SUM-2 = SUM-2 + (DIGIT-VAL * (12 - IDX))
               ADD 1 TO IDX
           END-PERFORM

           COMPUTE REM-2 = FUNCTION MOD(SUM-2, 11)
           IF REM-2 < 2
               MOVE 0 TO EXPECTED-2
           ELSE
               COMPUTE EXPECTED-2 = 11 - REM-2
           END-IF

           MOVE EXPECTED-2 TO EXPECTED-2-CHAR
           IF CPF-INPUT(11:1) = EXPECTED-2-CHAR
               MOVE 'S' TO VALID-FLAG
           ELSE
               MOVE 'N' TO VALID-FLAG
           END-IF.
       END PROGRAM VALIDA-CPF.
