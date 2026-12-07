param([string]$OutputPath = (Join-Path $PSScriptRoot '../../reports/phase1a_environment.json'))
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,VirtualizationFirmwareEnabled
$wsl = ((& wsl --list --verbose | Out-String) -replace [char]0, '').Trim()
$wslVersion = ((& wsl --version | Out-String) -replace [char]0, '').Trim()
$gpu = & nvidia-smi --query-gpu=name,driver_version,memory.total,compute_cap --format=csv,noheader,nounits |
    ConvertFrom-Csv -Header model,driver,vram_mib,compute_capability
if ($LASTEXITCODE -ne 0) { throw 'nvidia-smi failed' }
$cuda = & nvidia-smi | Select-String 'CUDA (UMD )?Version:' | Select-Object -First 1
$admin = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
$ubuntu = $wsl -match '(?im)^\s*\*?\s*Ubuntu\S*\s+'
$report = [ordered]@{
    checked_at = (Get-Date).ToString('o')
    windows = @{ edition=$os.Caption; build=$os.BuildNumber; total_ram_kib=$os.TotalVisibleMemorySize; free_ram_kib=$os.FreePhysicalMemory }
    cpu = $cpu
    hypervisor_present = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
    gpu = $gpu
    cuda_driver = "$cuda".Trim()
    disks = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID,Size,FreeSpace)
    storage = @(Get-CimInstance Win32_DiskDrive | Select-Object Model,Size)
    motherboard = Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product
    memory_modules = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,ConfiguredClockSpeed)
    elevated = $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    wsl_version = $wslVersion
    distributions = $wsl
    service_states = @(Get-Service WslService,LxssManager,com.docker.service,Ollama -ErrorAction SilentlyContinue |
        Select-Object Name,@{Name='status';Expression={$_.Status.ToString()}})
    versions = @{ git=(& git --version); python=(& python --version); docker_client=(& docker --version) }
    ollama_default_dir_exists = Test-Path (Join-Path $env:USERPROFILE '.ollama/models')
    model_dir_override = $env:OLLAMA_MODELS
    listeners = @(netstat -ano -p tcp | Select-String ':(8000|8080|11434)\s' | ForEach-Object {$_.Line.Trim()})
    checks = [ordered]@{
        windows_hardware='PASS'; nvidia_smi='PASS'; wsl_runtime='PASS'
        ubuntu=$(if ($ubuntu) {'PASS'} else {'BLOCKED'})
        ubuntu_probe=$(if ($ubuntu) {'SKIPPED'} else {'BLOCKED'})
        docker_daemon='WARNING'
        windows_ollama=$(if (Get-Command ollama -ErrorAction SilentlyContinue) {'PASS'} else {'SKIPPED'})
        windows_uv=$(if (Get-Command uv -ErrorAction SilentlyContinue) {'PASS'} else {'SKIPPED'})
    }
}
if (!(Test-Path (Split-Path -Parent $OutputPath))) { throw 'Report directory is missing' }
$report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutputPath -Encoding UTF8
Write-Output $OutputPath
