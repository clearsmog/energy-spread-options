Attribute VB_Name = "SpreadOptions"
' Worksheet functions for a European spread option on two futures.
'
'   payoff of a call: Max(F1 - F2 - K, 0), one expiry, T in years
'   vols are lognormal (Black-76), rho is the correlation of the two returns
'   df is the discount factor to today
'   for a ratio spread F1 - h * F2 - K pass h * F2 as F2
'
'   =KirkSpread(F1, F2, K, vol1, vol2, rho, T, df, "call")
'   =KirkSpreadVol(F2, K, vol1, vol2, rho)
'   =KirkDelta1(...), =KirkDelta2(...), =KirkCorrSens(...)
'   =MargrabeSpread(F1, F2, vol1, vol2, rho, T, df, "call")
'
' The same formulas as src/energy_spread_options/pricing.py and greeks.py.
' With zero spread volatility or T = 0, KirkSpread returns the intrinsic value
' and the three sensitivities return #NUM!, where kirk_greeks raises an error.
' tests/vba_vectors.csv holds the Python values to compare against.
' Written for Excel on Windows and Mac.
Option Explicit

Private Function Phi(ByVal x As Double) As Double
    Phi = Application.WorksheetFunction.Norm_S_Dist(x, True)
End Function

Private Function PhiDensity(ByVal x As Double) As Double
    PhiDensity = Application.WorksheetFunction.Norm_S_Dist(x, False)
End Function

Private Function IsPut(ByVal optionKind As String) As Boolean
    IsPut = (LCase$(Trim$(optionKind)) = "put")
End Function

' Kirk's spread volatility: the short leg's vol is scaled by w = F2 / (F2 + K).
Public Function KirkSpreadVol(ByVal F2 As Double, ByVal K As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double) As Variant
    Dim w As Double, v As Double
    If F2 + K <= 0 Then
        KirkSpreadVol = CVErr(xlErrNum)
        Exit Function
    End If
    w = F2 / (F2 + K)
    v = vol1 * vol1 - 2 * rho * vol1 * vol2 * w + vol2 * vol2 * w * w
    If v < 0 Then v = 0
    KirkSpreadVol = Sqr(v)
End Function

' Kirk's approximation. Returns #NUM! when F2 + K <= 0, where it is undefined.
Public Function KirkSpread(ByVal F1 As Double, ByVal F2 As Double, ByVal K As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double, _
        ByVal T As Double, Optional ByVal df As Double = 1, _
        Optional ByVal optionKind As String = "call") As Variant
    Dim a As Double, sd As Double, d1 As Double, d2 As Double, callValue As Double
    If F1 <= 0 Or F2 <= 0 Or F2 + K <= 0 Or T < 0 Or Abs(rho) > 1 Then
        KirkSpread = CVErr(xlErrNum)
        Exit Function
    End If
    a = F2 + K
    sd = KirkSpreadVol(F2, K, vol1, vol2, rho) * Sqr(T)
    If sd <= 0 Then
        callValue = df * Application.WorksheetFunction.Max(F1 - a, 0)
    Else
        d1 = (Log(F1 / a) + 0.5 * sd * sd) / sd
        d2 = d1 - sd
        callValue = df * (F1 * Phi(d1) - a * Phi(d2))
    End If
    If IsPut(optionKind) Then
        KirkSpread = callValue - df * (F1 - a)      ' put-call parity
    Else
        KirkSpread = callValue
    End If
End Function

' Delta to the long leg.
Public Function KirkDelta1(ByVal F1 As Double, ByVal F2 As Double, ByVal K As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double, _
        ByVal T As Double, Optional ByVal df As Double = 1, _
        Optional ByVal optionKind As String = "call") As Variant
    Dim a As Double, sd As Double, d1 As Double
    If F1 <= 0 Or F2 <= 0 Or F2 + K <= 0 Or T <= 0 Then
        KirkDelta1 = CVErr(xlErrNum)
        Exit Function
    End If
    a = F2 + K
    sd = KirkSpreadVol(F2, K, vol1, vol2, rho) * Sqr(T)
    If sd <= 0 Then
        KirkDelta1 = CVErr(xlErrNum)
        Exit Function
    End If
    d1 = (Log(F1 / a) + 0.5 * sd * sd) / sd
    KirkDelta1 = df * Phi(d1)
    If IsPut(optionKind) Then KirkDelta1 = KirkDelta1 - df
End Function

' Delta to the short leg. The second term is there because Kirk's vol depends
' on F2 through w; -df * N(d2) alone is right only when K = 0.
Public Function KirkDelta2(ByVal F1 As Double, ByVal F2 As Double, ByVal K As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double, _
        ByVal T As Double, Optional ByVal df As Double = 1, _
        Optional ByVal optionKind As String = "call") As Variant
    Dim a As Double, w As Double, sig As Double, sd As Double
    Dim d1 As Double, d2 As Double, vs As Double, dSig As Double
    If F1 <= 0 Or F2 <= 0 Or F2 + K <= 0 Or T <= 0 Then
        KirkDelta2 = CVErr(xlErrNum)
        Exit Function
    End If
    a = F2 + K
    w = F2 / a
    sig = KirkSpreadVol(F2, K, vol1, vol2, rho)
    sd = sig * Sqr(T)
    If sd <= 0 Then
        KirkDelta2 = CVErr(xlErrNum)
        Exit Function
    End If
    d1 = (Log(F1 / a) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    vs = df * F1 * PhiDensity(d1) * Sqr(T)
    dSig = (vol2 * vol2 * w - rho * vol1 * vol2) / sig * K / (a * a)
    KirkDelta2 = -df * Phi(d2) + vs * dSig
    If IsPut(optionKind) Then KirkDelta2 = KirkDelta2 + df
End Function

' Price change for +0.01 of correlation. Negative for calls and puts alike:
' a spread option is short correlation.
Public Function KirkCorrSens(ByVal F1 As Double, ByVal F2 As Double, ByVal K As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double, _
        ByVal T As Double, Optional ByVal df As Double = 1) As Variant
    Dim a As Double, w As Double, sig As Double, sd As Double, d1 As Double
    If F1 <= 0 Or F2 <= 0 Or F2 + K <= 0 Or T <= 0 Then
        KirkCorrSens = CVErr(xlErrNum)
        Exit Function
    End If
    a = F2 + K
    w = F2 / a
    sig = KirkSpreadVol(F2, K, vol1, vol2, rho)
    sd = sig * Sqr(T)
    If sd <= 0 Then
        KirkCorrSens = CVErr(xlErrNum)
        Exit Function
    End If
    d1 = (Log(F1 / a) + 0.5 * sd * sd) / sd
    KirkCorrSens = -df * F1 * PhiDensity(d1) * Sqr(T) * vol1 * vol2 * w / sig / 100
End Function

' Exchange option (K = 0), exact.
Public Function MargrabeSpread(ByVal F1 As Double, ByVal F2 As Double, _
        ByVal vol1 As Double, ByVal vol2 As Double, ByVal rho As Double, _
        ByVal T As Double, Optional ByVal df As Double = 1, _
        Optional ByVal optionKind As String = "call") As Variant
    MargrabeSpread = KirkSpread(F1, F2, 0, vol1, vol2, rho, T, df, optionKind)
End Function
