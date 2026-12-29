function Enter-AhtRmsBackupRestoreLock {
  $mutex = [System.Threading.Mutex]::new($false, "AHT_RMS_BackupRestore_Operation")
  $acquired = $false
  try {
    try {
      $acquired = $mutex.WaitOne([TimeSpan]::FromMinutes(15))
    }
    catch [System.Threading.AbandonedMutexException] {
      # The previous process exited unexpectedly; ownership is granted to this process.
      $acquired = $true
    }
    if (-not $acquired) {
      throw "Another AHT RMS backup or restore operation is still running. Wait for it to finish and try again."
    }
    return $mutex
  }
  catch {
    $mutex.Dispose()
    throw
  }
}

function Exit-AhtRmsBackupRestoreLock {
  param([Parameter(Mandatory = $true)][System.Threading.Mutex]$Mutex)
  try {
    $Mutex.ReleaseMutex()
  }
  finally {
    $Mutex.Dispose()
  }
}
