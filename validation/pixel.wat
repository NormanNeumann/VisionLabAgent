;; Digits pixel reconstruction. Host supplies only two neighbouring means,
;; the training prior and three approved configuration values.
(module
  (func (export "predict")
    (param $x f64) (param $y f64) (param $mean f64)
    (param $v f64) (param $p f64) (param $offset f64) (result f64)
    (local $estimate f64)
    (local.set $estimate
      (f64.add
        (f64.mul (local.get $x) (f64.sub (f64.const 1) (local.get $v)))
        (f64.mul (local.get $y) (local.get $v))))
    (f64.min (f64.const 16)
      (f64.max (f64.const 0)
        (f64.add (local.get $offset)
          (f64.add
            (f64.mul (local.get $estimate) (f64.sub (f64.const 1) (local.get $p)))
            (f64.mul (local.get $mean) (local.get $p))))))))
